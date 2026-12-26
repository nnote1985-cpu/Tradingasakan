"""BTC spot backtest of a frozen draft revision: cash or BTC, no leverage, no shorts.

Clock: the loop walks 1h bars. Decisions happen at the close of each main-timeframe bar
(daily 00:00 UTC for presets) and use only bars closed by then; orders fill at the open
of the first valid 1h bar at or after the decision, with slippage. Stops and the HALT
check use 1h bars, so the order of prices inside an hour is an approximation.

Per decision, in this order: HALT (from the previous 1h close) → stop (intrabar) →
strategy exit → new entry. Entry needs the trend filter (if any) above 0 and the entry
weight higher than at the previous decision (the run starts with a previous weight of 0,
so a signal already on at the start buys at the first decision). Exit happens when the
exit weight (the entry rule's own, or a separate exit rule) falls. One position at a
time, no adding while held, no re-entry in a decision cycle that had a forced sell.

Sizing: risk budget = equity x Risk/Trade %, divided by the loss per BTC at the stop
including fees and stop slippage; capped by cash, target weight x equity and Max
Exposure x equity; rounded down to 0.00001 BTC; skipped below 5 USDT notional.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from trading.backtest_runs.spec import COST_MODELS, RISK_POLICIES, RunSpec
from trading.features.indicators import atr_wilder
from trading.strategies.library import catalog
from trading.strategies.library.bars import TIMEFRAMES, resample
from trading.strategies.library.profile import combine

QTY_STEP = 0.00001
MIN_NOTIONAL = 5.0
LIMITS = [
    "ลำดับราคาภายใน 1 ชั่วโมงเป็นค่าประมาณ: stop และราคาสูงสุดของแท่งตรวจจาก high/low ของแท่ง 1h",
    "HALT ตรวจที่ราคาปิดทุก 1 ชั่วโมง drawdown จริงจึงลึกกว่าเกณฑ์ได้",
    "นโยบายที่กลับมาเทรดหลัง HALT นับ drawdown ใหม่จากยอดตอนกลับมา drawdown รวมทั้งช่วงจึงเกินเกณฑ์ HALT ได้",
    "คิดค่าธรรมเนียมเป็น USDT ทั้งซื้อและขาย (Exchange จริงหักค่าธรรมเนียมฝั่งซื้อเป็น BTC)",
    "ใช้แท่งราคาจาก Binance public archive และถือว่ารู้ราคาปิดทันทีที่แท่งปิด ไม่ใช่การจำลองการเฝ้าราคาระดับ tick ของ Guardian",
]


@dataclass(frozen=True)
class Signals:
    decisions: pd.DatetimeIndex
    entry: np.ndarray         # entry weight at each decision (0, 0.5, 1)
    filter_ok: np.ndarray     # trend filter above 0 (True when there is no filter)
    exit_w: np.ndarray        # weight whose fall closes the position
    atr_decision: np.ndarray  # main-timeframe ATR at each decision (NaN when no ATR stop)
    atr_hourly: np.ndarray    # main-timeframe ATR as of each 1h close in the window


def _weight_at(rule: dict[str, Any], h1: pd.DataFrame, times: pd.DatetimeIndex) -> np.ndarray:
    tf = rule["timeframe"]
    w = catalog.get(rule["number"]).signal(resample(h1, tf), rule["params"], tf)
    out = w.reindex(w.index.union(times)).ffill().reindex(times).fillna(0.0)
    return out.to_numpy(dtype=float)


def _atr_at(h1: pd.DataFrame, tf: str, period: int, times: pd.DatetimeIndex) -> np.ndarray:
    bars = resample(h1, tf)
    bars = bars[bars["valid"]]
    a = pd.Series(atr_wilder(bars["high"].to_numpy(float), bars["low"].to_numpy(float), bars["close"].to_numpy(float), period),
                  index=bars.index + TIMEFRAMES[tf])
    return a.reindex(a.index.union(times)).ffill().reindex(times).to_numpy(dtype=float)


def build_signals(recipe: dict[str, Any], h1: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> Signals:
    tf = recipe["timeframe"]
    decisions = pd.date_range(start, end, freq=TIMEFRAMES[tf], inclusive="left")
    hour_closes = pd.date_range(start, end, freq="1h", inclusive="left") + pd.Timedelta(hours=1)
    if recipe["setup_mode"] == "preset":
        profile = recipe["preset_profile"]
        cols = [_weight_at(s, h1, decisions) for s in profile["strategies"]]
        entry = np.array([combine(list(row), profile["combine"]) for row in np.column_stack(cols)]) if cols else np.zeros(len(decisions))
        filter_ok = np.ones(len(decisions), dtype=bool)
        exit_w = entry
    else:
        entry = _weight_at(recipe["entry"], h1, decisions)
        filt = recipe.get("trend_filter")
        filter_ok = _weight_at(filt, h1, decisions) > 0 if filt else np.ones(len(decisions), dtype=bool)
        exit_w = _weight_at(recipe["exit_rule"], h1, decisions) if recipe.get("exit_rule") else entry
    stop = recipe["stop_loss"]
    if stop["kind"] == "fixed_percent":
        atr_d, atr_h = np.full(len(decisions), np.nan), np.full(len(hour_closes), np.nan)
    else:
        atr_d = _atr_at(h1, tf, int(stop["atr_period"]), decisions)
        atr_h = _atr_at(h1, tf, int(stop["atr_period"]), hour_closes)
    return Signals(decisions, entry, filter_ok, exit_w, atr_d, atr_h)


@dataclass
class _Pos:
    qty: float
    cost: float
    fees: float
    stop: float
    highest: float
    trade: dict[str, Any]


@dataclass
class _Book:
    cash: float
    pos: _Pos | None = None
    trades: list[dict[str, Any]] = field(default_factory=list)
    fees: float = 0.0


def _r(x: float, nd: int = 2) -> float:
    return round(float(x), nd)


def _iso(t: pd.Timestamp) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def simulate(spec: RunSpec, h1: pd.DataFrame, journal: bool = False) -> dict[str, Any]:
    """With ``journal`` the result also has ``decisions`` (one entry per decision, with the
    action taken or the reason for none) and ``state`` (cash, BTC and stop after the last
    hour). Paper books use both; backtest results stay unchanged without it."""
    recipe = spec.recipe
    cost, policy = COST_MODELS[spec.cost_model_id], RISK_POLICIES[spec.risk_policy_id]
    start, end = pd.Timestamp(spec.start_utc).tz_convert("UTC"), pd.Timestamp(spec.end_utc).tz_convert("UTC")
    sig = build_signals(recipe, h1, start, end)
    hours = pd.date_range(start, end, freq="1h", inclusive="left")
    bars = h1.reindex(hours)
    o, hi, lo, c = (bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    valid = ~(np.isnan(o) | np.isnan(hi) | np.isnan(lo) | np.isnan(c))
    if not valid.any():
        raise ValueError("no bars in the period")
    dec_at = {t: i for i, t in enumerate(sig.decisions)}
    stop_cfg = recipe["stop_loss"]
    risk_pct, max_exp = float(recipe["risk_per_trade_percent"]), float(recipe["max_exposure_percent"])

    book = _Book(cash=spec.initial_cash)
    skipped: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    pending: dict[str, Any] | None = None
    prev_entry, prev_exit = 0.0, float(sig.exit_w[0]) if len(sig.exit_w) else 0.0
    stopped_in_cycle = halted = halt_pending = False
    resume_after: pd.Timestamp | None = None
    equity = peak = spec.initial_cash
    hourly_max_dd = 0.0
    hours_in_pos = 0
    first = int(np.argmax(valid))
    bh_qty = spec.initial_cash / (o[first] * (1 + cost.slippage) * (1 + cost.fee_rate))
    bh_value = spec.initial_cash
    points: list[list[Any]] = []
    decisions: list[dict[str, Any]] = []
    fills: list[dict[str, Any]] = []
    marks: list[dict[str, Any]] = []

    def sell(t: pd.Timestamp, px: float, reason: str, decided_at: pd.Timestamp | None) -> None:
        p = book.pos
        assert p is not None
        fee = p.qty * px * cost.fee_rate
        proceeds = p.qty * px - fee
        book.cash += proceeds
        book.fees += fee
        pnl = proceeds - p.cost
        p.trade.update(stop_last=_r(p.stop), exit_decided_at=_iso(decided_at) if decided_at is not None else None, exit_at=_iso(t),
                       exit_price=_r(px), exit_reason=reason, fees=_r(p.fees + fee), pnl=_r(pnl),
                       ret=_r(pnl / p.cost, 6), open=False)
        book.trades.append(p.trade)
        book.pos = None
        if journal:
            fills.append({"side": "sell", "at": _iso(t), "price": px, "qty": p.qty, "fee": fee, "reason": reason,
                          "decided_at": _iso(decided_at) if decided_at is not None else None, "cash_after": book.cash})

    def buy(t: pd.Timestamp, open_px: float, order: dict[str, Any]) -> None:
        fill = open_px * (1 + cost.slippage)
        eq = book.cash
        if stop_cfg["kind"] == "fixed_percent":
            stop = fill * (1 - float(stop_cfg["percent"]) / 100)
        else:
            atr = order["atr"]
            if not math.isfinite(atr):
                skipped.append({"decided_at": _iso(order["decided_at"]), "reason": "ATR is not available yet"})
                return
            stop = fill - float(stop_cfg["atr_multiple"]) * atr
        if stop <= 0:
            skipped.append({"decided_at": _iso(order["decided_at"]), "reason": "stop would be at or below zero"})
            return
        loss_per_btc = fill * (1 + cost.fee_rate) - stop * (1 - cost.stop_slippage) * (1 - cost.fee_rate)
        caps = {"risk": eq * risk_pct / 100 / loss_per_btc, "cash": eq / (fill * (1 + cost.fee_rate)),
                "target_weight": order["weight"] * eq / fill, "max_exposure": max_exp / 100 * eq / fill}
        bound = min(caps, key=lambda k: caps[k])
        qty = math.floor(caps[bound] / QTY_STEP + 1e-9) * QTY_STEP
        if qty * fill < MIN_NOTIONAL:
            skipped.append({"decided_at": _iso(order["decided_at"]), "reason": f"order below {MIN_NOTIONAL:g} USDT (limited by {bound})"})
            return
        fee = qty * fill * cost.fee_rate
        book.cash -= qty * fill + fee
        book.fees += fee
        trade = {"n": len(book.trades) + 1, "entry_decided_at": _iso(order["decided_at"]), "entry_at": _iso(t),
                 "entry_price": _r(fill), "qty": round(qty, 5), "weight": order["weight"], "size_limit": bound,
                 "stop_initial": _r(stop), "risk_usdt": _r(qty * loss_per_btc)}
        book.pos = _Pos(qty=qty, cost=qty * fill + fee, fees=fee, stop=stop, highest=fill, trade=trade)
        if journal:
            fills.append({"side": "buy", "at": _iso(t), "price": fill, "qty": qty, "fee": fee, "reason": "entry_signal",
                          "decided_at": _iso(order["decided_at"]), "cash_after": book.cash, "stop": stop})

    for k, t in enumerate(hours):
        # 1. decision at this hour boundary (bars closed by t)
        d = dec_at.get(t)
        if d is not None and halted and policy.resume == "fresh_signal" and book.pos is None and pending is None \
                and resume_after is not None and t >= resume_after:
            halted = halt_pending = False
            peak = equity
            events[-1]["resumed_at"] = _iso(t)
            resume_after = None
        if d is not None:
            w_e, w_x = float(sig.entry[d]), float(sig.exit_w[d])
            n_skipped = len(skipped)
            action, why = "none", ""
            if halted:
                why = "halted"
            elif pending is not None:
                why = "an earlier order is still waiting for a bar"
            else:
                if book.pos is not None and w_x < prev_exit:
                    pending = {"side": "sell", "reason": "exit_signal", "decided_at": t}
                    action = "sell"
                elif book.pos is None and w_e > prev_entry:
                    if stopped_in_cycle:
                        skipped.append({"decided_at": _iso(t), "reason": "no re-entry after a forced sell in this cycle"})
                    elif not sig.filter_ok[d]:
                        skipped.append({"decided_at": _iso(t), "reason": "trend filter is off"})
                    else:
                        pending = {"side": "buy", "weight": w_e, "atr": float(sig.atr_decision[d]), "decided_at": t}
                        action = "buy"
                elif book.pos is not None:
                    why = "holding; exit weight did not fall"
                else:
                    why = "no position; entry weight did not rise"
            if journal:
                if len(skipped) > n_skipped:
                    action, why = "skip", skipped[-1]["reason"]
                decisions.append({"at": _iso(t), "entry_w": _r(w_e, 6), "exit_w": _r(w_x, 6),
                                  "filter_ok": bool(sig.filter_ok[d]), "action": action, "reason": why})
            prev_entry, prev_exit = w_e, w_x
            stopped_in_cycle = False
        # 2. HALT from the previous close beats everything else
        if halt_pending and not halted:
            halted = True
            if pending is not None and pending["side"] == "buy":
                skipped.append({"decided_at": _iso(pending["decided_at"]), "reason": "cancelled by HALT"})
            pending = {"side": "sell", "reason": "halt", "decided_at": t} if book.pos is not None else None
            if pending is None:
                resume_after = t + pd.Timedelta(days=policy.cooldown_days)
        if valid[k]:
            # 3. orders at the open
            if pending is not None:
                if pending["side"] == "sell" and book.pos is not None:
                    sell(t, o[k] * (1 - cost.slippage), pending["reason"], pending["decided_at"])
                    if pending["reason"] == "halt":
                        events[-1].update(sold_at=_iso(t), sell_price=book.trades[-1]["exit_price"],
                                          drawdown_at_sell=_r(1 - book.cash / peak, 6))
                        resume_after = t + pd.Timedelta(days=policy.cooldown_days)
                elif pending["side"] == "buy" and book.pos is None:
                    buy(t, o[k], pending)
                pending = None
            # 4. stop inside the hour
            p = book.pos
            if p is not None:
                if o[k] <= p.stop:
                    sell(t, o[k] * (1 - cost.stop_slippage), "stop_gap", None)
                    stopped_in_cycle = True
                elif lo[k] <= p.stop:
                    sell(t, p.stop * (1 - cost.stop_slippage), "stop", None)
                    stopped_in_cycle = True
            # 5. close: mark, HALT check, trailing stop for the next hour
            p = book.pos
            equity = book.cash + (p.qty * c[k] if p else 0.0)
            bh_value = bh_qty * c[k] if k >= first else bh_value
            peak = max(peak, equity)
            dd = 1 - equity / peak
            hourly_max_dd = max(hourly_max_dd, dd)
            if p is not None:
                hours_in_pos += 1
                if stop_cfg["kind"] == "trailing_atr":
                    p.highest = max(p.highest, hi[k])
                    atr = sig.atr_hourly[k]
                    if math.isfinite(atr):
                        p.stop = max(p.stop, p.highest - float(stop_cfg["atr_multiple"]) * atr)
            if dd >= policy.halt_drawdown and not halted and not halt_pending:
                halt_pending = True
                events.append({"kind": "halt", "at": _iso(t + pd.Timedelta(hours=1)), "drawdown": _r(dd, 6),
                               "equity": _r(equity), "peak": _r(peak)})
        if (t + pd.Timedelta(hours=1)).hour == 0:
            points.append([t.strftime("%Y-%m-%d"), _r(equity), _r(bh_value)])
            if journal:
                marks.append({"day": t.strftime("%Y-%m-%d"), "cash": book.cash, "qty": book.pos.qty if book.pos else 0.0,
                              "close": float(c[k]) if valid[k] else None, "equity": equity, "bh": bh_value})

    if book.pos is not None:
        p = book.pos
        last_c = c[valid][-1]
        mark = p.qty * last_c * (1 - cost.fee_rate)
        p.trade.update(stop_last=_r(p.stop), exit_decided_at=None, exit_at=None, exit_price=None, exit_reason="open_at_end", fees=_r(p.fees),
                       pnl=_r(mark - p.cost), ret=_r((mark - p.cost) / p.cost, 6), open=True)
        book.trades.append(p.trade)
    summary = metrics(points, book.trades, spec.initial_cash, hours_in_pos, len(hours), hourly_max_dd, book.fees, len(events))
    out = {"engine_version": spec.engine_version, "summary": summary, "trades": book.trades, "skipped": skipped,
           "events": events, "equity": points, "limits": LIMITS}
    if journal:
        last = int(np.flatnonzero(valid)[-1])
        out["decisions"] = decisions
        out["fills"] = fills
        out["marks"] = marks
        out["state"] = {"at": _iso(hours[last] + pd.Timedelta(hours=1)), "cash": book.cash, "qty": book.pos.qty if book.pos else 0.0,
                        "stop": book.pos.stop if book.pos else None, "close": float(c[last]), "equity": equity, "peak": peak,
                        "halted": halted or halt_pending, "pending": None if pending is None else pending["side"],
                        "fees": book.fees}
    return out


def _max_dd(values: list[float]) -> tuple[float, int]:
    peak, worst, under, longest = -math.inf, 0.0, 0, 0
    for v in values:
        if v >= peak:
            peak, under = v, 0
        else:
            under += 1
            longest = max(longest, under)
        worst = max(worst, 1 - v / peak if peak > 0 else 0.0)
    return worst, longest


def _ratios(eq: list[float]) -> tuple[float | None, float | None]:
    r = np.diff(np.asarray(eq, dtype=float)) / np.asarray(eq[:-1], dtype=float)
    if len(r) < 2 or r.std(ddof=1) == 0:
        return None, None
    sharpe = r.mean() / r.std(ddof=1) * math.sqrt(365)
    down = r[r < 0]
    sortino = r.mean() / math.sqrt((down ** 2).mean()) * math.sqrt(365) if len(down) else None
    return round(float(sharpe), 3), (round(float(sortino), 3) if sortino is not None else None)


def metrics(points: list[list[Any]], trades: list[dict[str, Any]], initial: float, hours_in: int, hours: int,
            hourly_max_dd: float, fees: float, halts: int) -> dict[str, Any]:
    eq = [initial] + [p[1] for p in points]
    bh = [initial] + [p[2] for p in points]
    days = len(points)
    dd, recovery = _max_dd(eq)
    bh_dd, _ = _max_dd(bh)
    sharpe, sortino = _ratios(eq)
    bh_sharpe, _ = _ratios(bh)
    closed = [t for t in trades if not t["open"]]
    wins = [t["pnl"] for t in closed if t["pnl"] > 0]
    losses = [t["pnl"] for t in closed if t["pnl"] <= 0]
    final = eq[-1]
    return {
        "final_equity": _r(final), "net_return": _r(final / initial - 1, 6),
        "cagr": _r((final / initial) ** (365 / days) - 1, 6) if days and final > 0 else None,
        "sharpe": sharpe, "sortino": sortino, "max_drawdown": _r(dd, 6), "max_drawdown_hourly": _r(hourly_max_dd, 6),
        "longest_underwater_days": recovery,
        "trades_closed": len(closed), "trades_open": len(trades) - len(closed),
        "win_rate": _r(len(wins) / len(closed), 6) if closed else None,
        "profit_factor": _r(sum(wins) / -sum(losses), 4) if losses and sum(losses) < 0 else None,
        "avg_trade_return": _r(sum(t["ret"] for t in closed) / len(closed), 6) if closed else None,
        "exposure": _r(hours_in / hours, 6) if hours else None, "fees": _r(fees), "halts": halts,
        "stops": sum(t["exit_reason"] in ("stop", "stop_gap") for t in closed), "days": days,
        "buy_and_hold": {"final_equity": _r(bh[-1]), "net_return": _r(bh[-1] / initial - 1, 6), "max_drawdown": _r(bh_dd, 6),
                         "sharpe": bh_sharpe},
    }


def result_checksum(result: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
