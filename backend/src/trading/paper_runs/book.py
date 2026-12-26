"""A paper book's frozen spec and one deterministic step.

A step reruns the backtest's own ``simulate`` from the book's start to the last closed hour
over the bars the book has seen, then turns the result into events with stable keys. Rerunning
over the same bars gives the same events, so a restart can insert them again with
``on conflict do nothing`` and nothing is duplicated.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd

from trading.backtest_runs.dataset import MAX_GAP_HOURS, gaps
from trading.backtest_runs.engine import simulate
from trading.backtest_runs.spec import ENGINE_VERSION, RunSpec, Unsupported, body_hash, warmup
from trading.paper_runs.live import LIVE_DATASET_ID

CASH_TOLERANCE = 0.01
QTY_TOLERANCE = 1e-8


class BookError(RuntimeError):
    """The step cannot run (data hole, engine change); the book keeps its history."""


class Diverged(RuntimeError):
    """The recomputed past differs from what was recorded, or cash/BTC do not reconcile."""


def open_spec(run_spec: dict[str, Any], start: pd.Timestamp, initial_cash: float) -> RunSpec:
    """Copy a backtest run's frozen spec for a book starting at ``start`` (00:00 UTC)."""
    src = RunSpec.model_validate(run_spec)
    if src.engine_version != ENGINE_VERSION:
        raise Unsupported(f"run นี้ใช้ engine {src.engine_version} แต่ตอนนี้เป็น {ENGINE_VERSION} ให้รัน backtest ใหม่ก่อน")
    if body_hash(src.recipe) != src.profile_hash:
        raise Unsupported("เนื้อหา revision ใน run ไม่ตรงกับ hash")
    start = start.tz_convert("UTC")
    if start != start.floor("1D"):
        raise Unsupported("พอร์ต Paper ต้องเริ่มที่ 00:00 UTC")
    if not 100 <= initial_cash <= 10_000_000:
        raise Unsupported("ทุนตั้งต้นต้องอยู่ระหว่าง 100 ถึง 10,000,000 USDT")
    return src.model_copy(update={"dataset_id": LIVE_DATASET_ID, "start_utc": start.to_pydatetime(),
                                  "end_utc": (start + pd.Timedelta(days=1)).to_pydatetime(),
                                  "load_start_utc": (start - warmup(src.recipe)).to_pydatetime(),
                                  "initial_cash": float(initial_cash)})


@dataclass(frozen=True)
class Event:
    key: str
    kind: str          # decision | buy | sell | skip | halt
    at: str            # ISO UTC of the decision or fill
    payload: dict[str, Any]

    def content(self) -> str:
        return json.dumps(self.payload, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class Step:
    end: pd.Timestamp                 # bars closed by this time were used
    events: list[Event]
    marks: list[dict[str, Any]]       # one per finished UTC day
    state: dict[str, Any]
    summary: dict[str, Any]


def _f(x: float | None, nd: int) -> float | None:
    return None if x is None else round(float(x), nd)


def step(spec: RunSpec, h1: pd.DataFrame, end: pd.Timestamp) -> Step | None:
    """Simulate the book from its start to ``end`` (exclusive, on the hour). None before the
    first hour of the book has closed."""
    if spec.engine_version != ENGINE_VERSION:
        raise BookError(f"พอร์ตตรึง engine {spec.engine_version} แต่โค้ดตอนนี้เป็น {ENGINE_VERSION} หยุดไว้ไม่คำนวณต่อ")
    start = pd.Timestamp(spec.start_utc).tz_convert("UTC")
    load_start = pd.Timestamp(spec.load_start_utc).tz_convert("UTC")
    end = end.tz_convert("UTC").floor("1h")
    if end <= start:
        return None
    bars = h1[(h1.index >= load_start) & (h1.index < end)]
    holes = gaps(bars, load_start, end)
    worst = max(holes, key=lambda g: int(str(g["hours"])), default=None)
    if worst is not None and int(str(worst["hours"])) > MAX_GAP_HOURS:
        raise BookError(f"ข้อมูลขาด {worst['hours']} ชั่วโมงตั้งแต่ {worst['from']} รอข้อมูลก่อน")
    if bars[bars.index >= start].empty:
        return None
    res = simulate(spec.model_copy(update={"end_utc": end.to_pydatetime()}), bars, journal=True)
    events: list[Event] = []
    for d in res["decisions"]:
        events.append(Event(f"decision:{d['at']}", "decision", d["at"], d))
    for f in res["fills"]:
        payload = {"side": f["side"], "price": _f(f["price"], 8), "qty": _f(f["qty"], 8), "fee": _f(f["fee"], 8),
                   "reason": f["reason"], "decided_at": f["decided_at"], "cash_after": _f(f["cash_after"], 8)}
        if "stop" in f:
            payload["stop"] = _f(f["stop"], 8)
        events.append(Event(f"{f['side']}:{f['at']}", f["side"], f["at"], payload))
    for s in res["skipped"]:
        events.append(Event(f"skip:{s['decided_at']}", "skip", s["decided_at"], s))
    for h in res["events"]:
        # Only what is known at the HALT close: the sale shows up as a sell fill, the resume as its own
        # event, so a recorded HALT never changes when later hours are added.
        events.append(Event(f"halt:{h['at']}", "halt", h["at"], {k: h[k] for k in ("kind", "at", "drawdown", "equity", "peak")}))
        if "resumed_at" in h:
            events.append(Event(f"halt:resume:{h['resumed_at']}", "halt", h["resumed_at"],
                                {"kind": "resume", "at": h["resumed_at"], "halted_at": h["at"]}))
    marks = [{"day": m["day"], "cash": _f(m["cash"], 8), "qty": _f(m["qty"], 8), "close": _f(m["close"], 8),
              "equity": _f(m["equity"], 8), "bh": _f(m["bh"], 8)} for m in res["marks"]]
    state = {k: (_f(v, 8) if isinstance(v, float) else v) for k, v in res["state"].items()}
    reconcile(spec.initial_cash, res["fills"], res["state"])
    return Step(end, events, marks, state, res["summary"])


def reconcile(initial_cash: float, fills: list[dict[str, Any]], state: dict[str, Any]) -> None:
    """Cash and BTC rebuilt from the fills alone must match the engine's end state."""
    cash, qty = float(initial_cash), 0.0
    for f in fills:
        if f["side"] == "buy":
            cash -= f["qty"] * f["price"] + f["fee"]
            qty += f["qty"]
        else:
            cash += f["qty"] * f["price"] - f["fee"]
            qty -= f["qty"]
    if abs(cash - state["cash"]) > CASH_TOLERANCE or abs(qty - state["qty"]) > QTY_TOLERANCE:
        raise Diverged(f"ยอดไม่ตรง: จาก fills cash {cash:.2f} BTC {qty:.8f} แต่ engine {state['cash']:.2f} / {state['qty']:.8f}")


def compare(stored: dict[str, str], events: list[Event]) -> tuple[list[Event], list[dict[str, str | None]]]:
    """Split recomputed events into new ones and changes to the recorded past: a stored key
    whose content differs, or that the recomputation no longer produces."""
    new: list[Event] = []
    changed: list[dict[str, str | None]] = []
    seen = set()
    for e in events:
        seen.add(e.key)
        old = stored.get(e.key)
        if old is None:
            new.append(e)
        elif old != e.content():
            changed.append({"key": e.key, "recorded": old, "recomputed": e.content()})
    changed += [{"key": k, "recorded": v, "recomputed": None} for k, v in stored.items() if k not in seen]
    return new, changed


def started_at(now: datetime) -> pd.Timestamp:
    """A book opened now starts at the next 00:00 UTC."""
    return (pd.Timestamp(now).tz_convert("UTC") + pd.Timedelta(days=1)).floor("1D")
