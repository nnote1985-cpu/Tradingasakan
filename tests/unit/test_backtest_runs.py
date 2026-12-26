"""Backtest runs from draft revisions (docs/backtest-runs-plan.md): hand-computed trades,
stops, gaps, HALT, lookahead, determinism, spec freezing and the dataset guard."""

from __future__ import annotations

import copy
import hashlib
import io
import math
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from trading.backtest_runs import dataset
from trading.backtest_runs.engine import QTY_STEP, result_checksum, simulate
from trading.backtest_runs.spec import RunRequest, RunSpec, Unsupported, body_hash, build_spec

T0 = pd.Timestamp("2024-01-01", tz="UTC")
FEE, SLIP, STOP_SLIP = 0.001, 0.0002, 0.0005


def bars(day_prices: list[float], overrides: dict[pd.Timestamp, dict[str, float]] | None = None) -> pd.DataFrame:
    """Flat hours at each day's price; ``overrides`` sets o/h/l/c of single hours."""
    idx = pd.date_range(T0, periods=24 * len(day_prices), freq="1h", tz="UTC")
    px = np.repeat(np.asarray(day_prices, dtype=float), 24)
    df = pd.DataFrame({"open": px, "high": px, "low": px, "close": px, "volume": 1.0}, index=idx)
    for t, row in (overrides or {}).items():
        for k, v in row.items():
            df.loc[t, k] = v
    df.index.name = "open_time"
    return df


def recipe(stop: dict[str, Any], risk: float = 2, max_exp: float = 100, sma: int = 10, **kw: Any) -> dict[str, Any]:
    body = {"schema_version": "bot-recipe-draft-v1", "status": "draft", "name": "test", "instrument": "BTCUSDT_SPOT",
            "timeframe": "1d", "setup_mode": "custom", "preset_profile": None, "preset_strategy_versions": {},
            "trend_filter": None, "entry": {"number": 7, "version": "1.0", "timeframe": "1d", "params": {"sma": sma}},
            "stop_loss": stop, "exit_kind": "entry_signal", "exit_rule": None,
            "risk_per_trade_percent": risk, "max_exposure_percent": max_exp, "notes": ""}
    body.update(kw)
    return body


PCT = {"kind": "fixed_percent", "atr_period": None, "atr_multiple": None, "percent": 10}


def spec_for(body: dict[str, Any], start_day: int, end_day: int, cash: float = 10_000) -> RunSpec:
    return RunSpec(profile_id="p", revision=1, profile_hash=body_hash(body), recipe=body, dataset_id=dataset.DATASET_ID,
                   start_utc=(T0 + pd.Timedelta(days=start_day)).to_pydatetime(),
                   end_utc=(T0 + pd.Timedelta(days=end_day)).to_pydatetime(),
                   load_start_utc=T0.to_pydatetime(), initial_cash=cash, cost_model_id="spot-base-v1", risk_policy_id="halt25-v1")


def day(n: int, hour: int = 0) -> pd.Timestamp:
    return T0 + pd.Timedelta(days=n, hours=hour)


def expected_qty(equity: float, fill: float, stop: float, risk: float) -> float:
    loss = fill * (1 + FEE) - stop * (1 - STOP_SLIP) * (1 - FEE)
    q = min(equity * risk / 100 / loss, equity / (fill * (1 + FEE)), equity / fill)
    return math.floor(q / QTY_STEP + 1e-9) * QTY_STEP


# ---- the hand-computed walk-through ----------------------------------------------------------

def hand_case() -> tuple[RunSpec, pd.DataFrame]:
    """100 for 20 days; 110 on day 20 (SMA10 cross → buy at day 21 00:00); a 1h low of 95 on day 21
    10:00 hits the 10% stop; 90 on days 22–30; 120 rising 0.5/day from day 31 (buy at day 32
    00:00); 112 on day 45 (close below SMA → sell at day 46 00:00 open)."""
    prices = [100.0] * 20 + [110.0] * 2 + [90.0] * 9 + [120.0 + 0.5 * i for i in range(14)] + [112.0] * 5
    h1 = bars(prices, {day(21, 10): {"low": 95.0}})
    return spec_for(recipe(PCT), 15, 50), h1


def test_hand_computed_trades() -> None:
    spec, h1 = hand_case()
    res = simulate(spec, h1)
    t1, t2 = res["trades"]
    # trade 1: buy day 21 00:00 at 110 + slippage, stopped at day 21 10:00
    fill1 = 110 * (1 + SLIP)
    stop1 = fill1 * 0.9
    q1 = expected_qty(10_000, fill1, stop1, 2)
    assert t1["entry_decided_at"] == "2024-01-22T00:00:00Z" and t1["entry_at"] == "2024-01-22T00:00:00Z"
    assert t1["qty"] == pytest.approx(q1) and t1["entry_price"] == pytest.approx(fill1, abs=0.005)
    assert t1["exit_reason"] == "stop" and t1["exit_at"] == "2024-01-22T10:00:00Z"
    exit1 = stop1 * (1 - STOP_SLIP)
    cash1 = 10_000 - q1 * fill1 * (1 + FEE) + q1 * exit1 * (1 - FEE)
    assert t1["pnl"] == pytest.approx(cash1 - 10_000, abs=0.01)
    assert t1["risk_usdt"] == pytest.approx(200, abs=0.5)        # 2% of 10,000 lost at the stop
    # trade 2: buy day 32 00:00 at 120, exit on the signal at day 46 00:00 at 112
    fill2 = 120.5 * (1 + SLIP)
    q2 = expected_qty(cash1, fill2, fill2 * 0.9, 2)
    assert t2["entry_at"] == "2024-02-02T00:00:00Z" and t2["qty"] == pytest.approx(q2)
    assert t2["exit_reason"] == "exit_signal" and t2["exit_decided_at"] == "2024-02-16T00:00:00Z"
    exit2 = 112 * (1 - SLIP)
    final = cash1 - q2 * fill2 * (1 + FEE) + q2 * exit2 * (1 - FEE)
    assert res["summary"]["final_equity"] == pytest.approx(final, abs=0.01)
    assert res["summary"]["trades_closed"] == 2 and res["summary"]["stops"] == 1
    assert res["summary"]["fees"] == pytest.approx(q1 * FEE * (fill1 + exit1) + q2 * FEE * (fill2 + exit2), abs=0.01)
    # the book never goes short or below zero cash
    assert all(p[1] > 0 for p in res["equity"])
    # one equity point per UTC day in the window
    assert len(res["equity"]) == 35 and res["equity"][0][0] == "2024-01-16"


def test_rerun_is_identical() -> None:
    spec, h1 = hand_case()
    assert result_checksum(simulate(spec, h1)) == result_checksum(simulate(spec, h1))


def test_gap_below_stop_fills_at_the_open() -> None:
    prices = [100.0] * 20 + [110.0] * 2 + [110.0] * 10
    h1 = bars(prices, {day(21, 5): {"open": 90.0, "high": 92.0, "low": 89.0, "close": 91.0}})
    res = simulate(spec_for(recipe(PCT), 15, 30), h1)
    t = res["trades"][0]
    assert t["exit_reason"] == "stop_gap" and t["exit_price"] == pytest.approx(90 * (1 - STOP_SLIP), abs=0.005)


def test_trailing_atr_moves_up_from_closed_bars_only() -> None:
    prices = [100.0] * 30 + [100.0 + 2 * i for i in range(1, 16)]
    h1 = bars(prices)
    stop = {"kind": "trailing_atr", "atr_period": 5, "atr_multiple": 2, "percent": None}
    res = simulate(spec_for(recipe(stop), 25, 45), h1)
    t = res["trades"][0]
    assert t["exit_reason"] == "open_at_end"
    # day 30 closes at 102 → buy at the day-31 open (104). Daily TR is 0 while flat and 2 after,
    # Wilder ATR(5) = (4*prev + 2)/5 per day: 0.4 at entry; the stop trails 2 ATR below the highest
    # high of closed bars, using the ATR of the last closed day.
    assert t["entry_at"] == "2024-02-01T00:00:00Z"
    assert t["stop_initial"] == pytest.approx(104 * (1 + SLIP) - 2 * 0.4, abs=0.01)
    a = 0.0
    for _ in range(14):          # days 30..43: during day 44 the hourly high is 130 and the last closed day is 43
        a = (4 * a + 2) / 5
    assert t["stop_last"] == pytest.approx(130 - 2 * a, abs=0.01)


def test_halt_sells_at_next_open_and_stays_out() -> None:
    # full position (risk 100%, stop 50%), price falls 1%/day from day 22, signal comes back later
    prices = [100.0] * 20 + [110.0] * 2 + [110.0 * 0.97 ** i for i in range(1, 16)] + [200.0] * 10
    stop = {"kind": "fixed_percent", "atr_period": None, "atr_multiple": None, "percent": 50}
    never_exit = {"number": 7, "version": "1.0", "timeframe": "1d", "params": {"sma": 300}}   # weight stays 0
    body = recipe(stop, risk=100, max_exp=100, exit_kind="strategy_signal", exit_rule=never_exit)
    res = simulate(spec_for(body, 15, 47), bars(prices))
    halts = res["events"]
    assert len(halts) == 1 and halts[0]["drawdown"] >= 0.25
    assert res["trades"][0]["exit_reason"] == "halt" and res["trades"][0]["exit_at"] == halts[0]["sold_at"]
    assert halts[0]["drawdown_at_sell"] >= 0.25                    # reported even past the threshold
    assert len(res["trades"]) == 1                                  # no buy after HALT
    assert res["summary"]["halts"] == 1


def test_no_reentry_in_the_cycle_of_a_forced_sell(monkeypatch: pytest.MonkeyPatch) -> None:
    """Entry weight 0 → 0.5 (buy) → stop on day 2 → 1 at the decision after the stop: skipped."""
    from trading.backtest_runs import engine
    h1 = bars([100.0] * 30, {day(21, 10): {"low": 80.0}})
    spec = spec_for(recipe(PCT), 20, 25)
    n = 5
    decisions = pd.date_range(day(20), day(25), freq="1D", inclusive="left")
    sig = engine.Signals(decisions, np.array([0.5, 0.5, 1.0, 0.5, 1.0]), np.ones(n, dtype=bool), np.array([0.5, 0.5, 1.0, 0.5, 1.0]),
                         np.full(n, np.nan), np.full(n * 24, np.nan))
    monkeypatch.setattr(engine, "build_signals", lambda *a: sig)
    res = engine.simulate(spec, h1)
    assert [t["entry_at"] for t in res["trades"]] == ["2024-01-21T00:00:00Z", "2024-01-25T00:00:00Z"]
    assert res["trades"][0]["exit_reason"] == "stop"
    assert res["skipped"] == [{"decided_at": "2024-01-23T00:00:00Z", "reason": "no re-entry after a forced sell in this cycle"}]


def test_trend_filter_blocks_entry_with_a_reason() -> None:
    prices = [100.0] * 20 + [110.0] * 10
    body = recipe(PCT, trend_filter={"number": 7, "version": "1.0", "timeframe": "1d", "params": {"sma": 300}})
    res = simulate(spec_for(body, 15, 29), bars(prices))
    assert res["trades"] == [] and res["skipped"][0]["reason"] == "trend filter is off"


def test_cutting_future_bars_does_not_change_the_past() -> None:
    spec, h1 = hand_case()
    full = simulate(spec, h1)
    cut = h1[h1.index < day(40)]
    part = simulate(spec_for(spec.recipe, 15, 40), cut)
    assert part["trades"][0] == full["trades"][0]
    assert part["trades"][1]["entry_at"] == full["trades"][1]["entry_at"]
    assert part["equity"] == full["equity"][: len(part["equity"])]


def test_preset_runs_daily_with_the_combined_weight() -> None:
    body = recipe(PCT, setup_mode="preset", entry=None, preset_strategy_versions={"7": "1.0"},
                  preset_profile={"profile_id": "x1", "version": 1, "name": "x", "status": "draft", "instrument": "BTCUSDT_SPOT",
                                  "decision_clock": "1d", "combine": "average", "risk_profile": "spot.v1", "ai_mode": "off", "notes": "",
                                  "strategies": [{"number": 7, "timeframe": "1d", "params": {"sma": 10}}]})
    spec, h1 = hand_case()
    res = simulate(spec_for(body, 15, 50), h1)
    assert [t["entry_at"] for t in res["trades"]] == [t["entry_at"] for t in simulate(spec, h1)["trades"]]


# ---- spec ------------------------------------------------------------------------------------

def req(start: str = "2022-01-01", end: str = "2025-01-01") -> RunRequest:
    return RunRequest(start_utc=datetime.fromisoformat(start).replace(tzinfo=UTC), end_utc=datetime.fromisoformat(end).replace(tzinfo=UTC))


def test_spec_pins_revision_and_refuses_changes() -> None:
    body = recipe(PCT)
    spec = build_spec("p", 3, body, body_hash(body), req())
    edited = copy.deepcopy(body)
    edited["risk_per_trade_percent"] = 5
    assert spec.recipe["risk_per_trade_percent"] == 2                    # a later edit is a new revision
    with pytest.raises(Unsupported, match="hash"):
        build_spec("p", 3, edited, body_hash(body), req())
    assert spec.digest() == build_spec("p", 3, body, body_hash(body), req()).digest()


@pytest.mark.parametrize(("change", "msg"), [
    ({"entry": {"number": 7, "version": "0.9", "timeframe": "1d", "params": {"sma": 10}}}, "version"),
    ({"entry": {"number": 7, "version": "1.0", "timeframe": "1d", "params": {}}}, "not pinned"),
    ({"instrument": "ETHUSDT_SPOT"}, "BTCUSDT"),
])
def test_spec_refuses_unsupported_recipes(change: dict[str, Any], msg: str) -> None:
    body = recipe(PCT, **change)
    with pytest.raises(Unsupported, match=msg):
        build_spec("p", 1, body, body_hash(body), req())


def test_spec_refuses_c2_and_short_history() -> None:
    body = recipe(PCT)
    with pytest.raises(Unsupported, match="C2"):
        build_spec("p", 1, body, body_hash(body), req("2025-01-01", "2026-02-01"))
    long_warmup = recipe(PCT, entry={"number": 5, "version": "1.0", "timeframe": "1d",
                                     "params": {"trend_ema": 200, "fast": 12, "slow": 26, "signal": 9}})
    with pytest.raises(Unsupported, match="เร็วที่สุดคือ 2019"):
        build_spec("p", 1, long_warmup, body_hash(long_warmup), req("2018-06-01", "2020-01-01"))


# ---- dataset ---------------------------------------------------------------------------------

def _zip_month(y: int, m: int, skip_days: set[int] | None = None) -> bytes:
    start = pd.Timestamp(year=y, month=m, day=1, tz="UTC")
    idx = pd.date_range(start, start + pd.offsets.MonthBegin(1), freq="1h", inclusive="left")
    idx = idx[[t.day not in (skip_days or set()) for t in idx]]
    ms = idx.as_unit("ms").asi8
    lines = [f"{t},1,2,0.5,1.5,10,{t + 3_599_999},0,0,0,0,0" for t in ms]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo(f"BTCUSDT-1h-{y}-{m:02d}.csv", date_time=(2020, 1, 1, 0, 0, 0)), "\n".join(lines))   # same bytes every call
    return buf.getvalue()


class FakeArchive:
    def __init__(self, skip: dict[tuple[int, int], set[int]] | None = None, bad: set[str] | None = None) -> None:
        self.calls: list[str] = []
        self.skip, self.bad = skip or {}, bad or set()

    def __call__(self, url: str) -> bytes | None:
        self.calls.append(url)
        name = url.rsplit("/", 1)[1]
        y, m = int(name[11:15]), int(name[16:18])
        if (y, m) >= (2026, 1):
            raise AssertionError("C2 month requested")
        blob = _zip_month(y, m, self.skip.get((y, m)))
        if name.endswith(".CHECKSUM"):
            sha = "0" * 64 if name[:-9] in self.bad else hashlib.sha256(blob).hexdigest()
            return f"{sha}  {name[:-9]}".encode()
        return blob


def test_dataset_verifies_caches_and_hashes(tmp_path: Path) -> None:
    fake = FakeArchive()
    cache = dataset.MonthCache(tmp_path, fake)
    a = dataset.load_h1(pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2024-03-01", tz="UTC"), cache)
    assert len(a.h1) == 60 * 24 and [f["month"] for f in a.files] == ["2024-01", "2024-02"] and a.gaps == []
    n = len(fake.calls)
    b = dataset.load_h1(pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2024-03-01", tz="UTC"), cache)
    assert len(fake.calls) == n and b.dataset_hash == a.dataset_hash          # second load is from the cache


def test_dataset_refuses_bad_checksum_c2_and_long_gaps(tmp_path: Path) -> None:
    with pytest.raises(dataset.DatasetError, match="checksum"):
        dataset.load_h1(pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2024-02-01", tz="UTC"),
                        dataset.MonthCache(tmp_path / "a", FakeArchive(bad={"BTCUSDT-1h-2024-01.zip"})))
    with pytest.raises(dataset.DatasetError, match="C2"):
        dataset.load_h1(pd.Timestamp("2025-12-01", tz="UTC"), pd.Timestamp("2026-02-01", tz="UTC"),
                        dataset.MonthCache(tmp_path / "b", FakeArchive()))
    with pytest.raises(dataset.DatasetError, match="C2"):
        dataset.MonthCache(tmp_path / "b", FakeArchive()).month(2026, 3)
    with pytest.raises(dataset.DatasetError, match="72 hours"):
        dataset.load_h1(pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2024-02-01", tz="UTC"),
                        dataset.MonthCache(tmp_path / "c", FakeArchive(skip={(2024, 1): {10, 11, 12}})))
    ok = dataset.load_h1(pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2024-02-01", tz="UTC"),
                         dataset.MonthCache(tmp_path / "d", FakeArchive(skip={(2024, 1): {10}})))
    assert ok.gaps == [{"from": "2024-01-10T00:00:00+00:00", "hours": 24}]


# ---- worker polling ---------------------------------------------------------------------------

def test_worker_polls_fast_after_a_job_and_slow_when_idle_and_survives_db_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    from trading.backtest_runs import worker
    jobs = iter([RuntimeError("db down"), True, False, False])
    now = [0.0]
    sleeps: list[float] = []

    def one(*_a: Any, **_k: Any) -> bool:
        j = next(jobs)
        if isinstance(j, Exception):
            raise j
        return j

    class Conn:
        def close(self) -> None: ...

    def sleep(s: float) -> None:
        sleeps.append(s)
        now[0] += s if len(sleeps) < 3 else 400        # the last idle stretch passes the 5-minute window

    monkeypatch.setattr(worker, "process_one", one)
    monkeypatch.setattr(worker, "git_commit", lambda: None)
    connects: list[int] = []
    worker.serve(lambda: connects.append(1) or Conn(), "t:1", dataset.MonthCache(Path(".")), lambda: len(sleeps) >= 3,
                 sleep=sleep, clock=lambda: now[0], log=lambda _m: None)
    # error → reconnect after the idle wait; job → straight to the next claim; empty → 3 s (just worked); empty → 3 s
    assert sleeps[0] == worker.IDLE_POLL_S and sleeps[1:] == [worker.BUSY_POLL_S, worker.BUSY_POLL_S]
    assert len(connects) == 2


def halt_case(policy: str, tail: list[float]) -> dict[str, Any]:
    """Full position falls 3%/day from day 22 until HALT, then ``tail``."""
    prices = [100.0] * 20 + [110.0] * 2 + [110.0 * 0.97 ** i for i in range(1, 16)] + tail
    stop = {"kind": "fixed_percent", "atr_period": None, "atr_multiple": None, "percent": 50}
    never_exit = {"number": 7, "version": "1.0", "timeframe": "1d", "params": {"sma": 300}}
    body = recipe(stop, risk=100, max_exp=100, exit_kind="strategy_signal", exit_rule=never_exit)
    spec = spec_for(body, 15, len(prices)).model_copy(update={"risk_policy_id": policy})
    return simulate(spec, bars(prices), journal=True)


def test_resume_waits_for_the_cooldown_and_a_fresh_entry() -> None:
    # the signal comes back on day 37 (decision day 38), inside the 7-day cooldown after the HALT sale;
    # it stays on, so nothing is bought until it drops and rises again on day 55 (decision day 56)
    res = halt_case("halt25-resume7-v1", [200.0] * 10 + [50.0] * 8 + [300.0] * 5)
    h = res["events"][0]
    sold = pd.Timestamp(h["sold_at"])
    assert pd.Timestamp(h["resumed_at"]) >= sold + pd.Timedelta(days=7)
    assert pd.Timestamp(h["resumed_at"]) == pd.Timestamp(h["resumed_at"]).floor("1D")   # at a decision
    assert [t["entry_at"] for t in res["trades"]][1:] == ["2024-02-26T00:00:00Z"]
    assert all(d["reason"] == "halted" for d in res["decisions"] if sold <= pd.Timestamp(d["at"]) < pd.Timestamp(h["resumed_at"]))
    assert res["summary"]["halts"] == 1


def test_never_policy_is_unchanged_by_the_resume_option() -> None:
    tail = [200.0] * 10 + [50.0] * 8 + [300.0] * 5
    never = halt_case("halt25-v1", tail)
    assert "resumed_at" not in never["events"][0] and len(never["trades"]) == 1
    spec, h1 = hand_case()
    res = simulate(spec, h1)
    res.pop("limits")      # display text; everything else equals the result before the resume option existed
    assert result_checksum(res) == "d1c47a99eca7f6fc632ccb7943e5bf82f3e5901cc0e4f50f40c7df59ecb40ed6"
