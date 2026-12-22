"""Paper books (docs/paper-runs-plan.md): the step reruns the backtest's simulate, its past
never changes as hours are added, restarts insert nothing new, and cash/BTC reconcile."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from tests.unit.test_backtest_runs import PCT, T0, bars, day, hand_case, recipe, spec_for
from trading.backtest_runs.engine import result_checksum, simulate
from trading.backtest_runs.spec import Unsupported
from trading.paper_runs import book, live


def paper_case() -> tuple[book.RunSpec, pd.DataFrame]:
    spec, h1 = hand_case()
    return spec.model_copy(update={"end_utc": (T0 + pd.Timedelta(days=60)).to_pydatetime()}), h1


def test_journal_leaves_backtest_result_unchanged() -> None:
    spec, h1 = hand_case()
    plain = simulate(spec, h1)
    full = simulate(spec, h1, journal=True)
    assert set(full) - set(plain) == {"decisions", "fills", "marks", "state"}
    assert result_checksum({k: full[k] for k in plain}) == result_checksum(plain)


def test_journal_explains_every_decision() -> None:
    spec, h1 = hand_case()
    res = simulate(spec, h1, journal=True)
    assert len(res["decisions"]) == 35
    acts = {d["at"]: (d["action"], d["reason"]) for d in res["decisions"]}
    assert acts["2024-01-22T00:00:00Z"][0] == "buy"
    assert acts["2024-01-23T00:00:00Z"] == ("none", "no position; entry weight did not rise")   # stopped out on the 22nd
    assert acts["2024-02-03T00:00:00Z"] == ("none", "holding; exit weight did not fall")
    assert all(a == "buy" or a == "sell" or r for a, r in acts.values())
    assert [f["side"] for f in res["fills"]] == ["buy", "sell", "buy", "sell"]
    assert [f["reason"] for f in res["fills"]][1] == "stop"


def test_step_matches_backtest_over_the_same_bars() -> None:
    spec, h1 = paper_case()
    s = book.step(spec, h1, T0 + pd.Timedelta(days=50))
    assert s is not None
    bt = simulate(spec.model_copy(update={"end_utc": (T0 + pd.Timedelta(days=50)).to_pydatetime()}), h1)
    assert s.summary == bt["summary"]
    assert [e.at for e in s.events if e.kind == "buy"] == [t["entry_at"] for t in bt["trades"]]


def test_past_never_changes_and_restart_adds_nothing() -> None:
    """Step every hour as the bars arrive: each step only adds events, never changes a recorded
    one; a second pass over the same hours (a restart) adds nothing."""
    spec, h1 = paper_case()
    stored: dict[str, str] = {}
    marks: dict[str, dict[str, object]] = {}
    start = pd.Timestamp(spec.start_utc)
    for end in pd.date_range(start + pd.Timedelta(hours=1), T0 + pd.Timedelta(days=50), freq="1h"):
        s = book.step(spec, h1[h1.index < end], end)
        assert s is not None
        new, changed = book.compare(stored, s.events)
        assert changed == []
        stored.update({e.key: e.content() for e in new})
        for m in s.marks:
            assert marks.setdefault(m["day"], m) == m
    final = book.step(spec, h1, T0 + pd.Timedelta(days=50))
    assert final is not None
    assert book.compare(stored, final.events) == ([], [])
    assert {e.key for e in final.events} == set(stored)


@pytest.mark.parametrize("policy", ["halt25-v1", "halt25-resume7-v1"])
def test_halt_and_resume_are_recorded_once_and_never_change(policy: str) -> None:
    """Hour by hour through a HALT: the HALT event is fixed at its close (its sale is a sell fill),
    and the resume is an event of its own."""
    prices = [100.0] * 20 + [110.0] * 2 + [110.0 * 0.97 ** i for i in range(1, 16)] + [200.0] * 10 + [50.0] * 8 + [300.0] * 5
    stop = {"kind": "fixed_percent", "atr_period": None, "atr_multiple": None, "percent": 50}
    never_exit = {"number": 7, "version": "1.0", "timeframe": "1d", "params": {"sma": 300}}
    body = recipe(stop, risk=100, max_exp=100, exit_kind="strategy_signal", exit_rule=never_exit)
    spec = spec_for(body, 15, 80).model_copy(update={"risk_policy_id": policy})
    h1 = bars(prices)
    stored: dict[str, str] = {}
    for end in pd.date_range(day(31), day(len(prices)), freq="1h"):
        s = book.step(spec, h1[h1.index < end], end)
        assert s is not None
        new, changed = book.compare(stored, s.events)
        assert changed == []
        stored.update({e.key: e.content() for e in new})
    halts = sorted(k for k in stored if k.startswith("halt:"))
    if policy == "halt25-v1":
        assert halts == ["halt:2024-02-01T01:00:00Z"]
    else:
        assert halts == ["halt:2024-02-01T01:00:00Z", "halt:resume:2024-02-09T00:00:00Z"]
        assert json.loads(stored["halt:resume:2024-02-09T00:00:00Z"])["halted_at"] == "2024-02-01T01:00:00Z"
        assert "buy:2024-02-26T00:00:00Z" in stored
    assert json.loads(stored["sell:2024-02-01T01:00:00Z"])["reason"] == "halt"


def test_changed_bar_is_reported_not_rewritten() -> None:
    spec, h1 = paper_case()
    s = book.step(spec, h1, T0 + pd.Timedelta(days=50))
    assert s is not None
    stored = {e.key: e.content() for e in s.events}
    edited = h1.copy()
    edited.loc[day(21, 10), "low"] = 105.0         # the stop (~99.02) no longer hits
    s2 = book.step(spec, edited, T0 + pd.Timedelta(days=50))
    assert s2 is not None
    _, changed = book.compare(stored, s2.events)
    assert changed


def test_reconcile_catches_a_mismatch() -> None:
    fills = [{"side": "buy", "qty": 1.0, "price": 100.0, "fee": 0.1}]
    book.reconcile(1000, fills, {"cash": 899.9, "qty": 1.0})
    with pytest.raises(book.Diverged):
        book.reconcile(1000, fills, {"cash": 899.0, "qty": 1.0})
    with pytest.raises(book.Diverged):
        book.reconcile(1000, fills, {"cash": 899.9, "qty": 0.9})


def test_long_hole_stops_the_step() -> None:
    spec, h1 = paper_case()
    holed = h1.drop(pd.date_range(day(30), periods=49, freq="1h"))
    with pytest.raises(book.BookError):
        book.step(spec, holed, T0 + pd.Timedelta(days=40))


def test_nothing_before_the_first_hour() -> None:
    spec, h1 = paper_case()
    assert book.step(spec, h1, pd.Timestamp(spec.start_utc)) is None


def test_engine_version_is_pinned() -> None:
    spec, h1 = paper_case()
    with pytest.raises(book.BookError):
        book.step(spec.model_copy(update={"engine_version": "spot-bt-v0"}), h1, T0 + pd.Timedelta(days=40))


def test_open_spec_copies_the_frozen_run() -> None:
    src = spec_for(recipe(PCT), 15, 50).model_dump(mode="json")
    start = pd.Timestamp("2026-12-20", tz="UTC")
    s = book.open_spec(src, start, 5000)
    assert s.recipe == src["recipe"] and s.profile_hash == src["profile_hash"] and s.revision == 1
    assert s.dataset_id == live.LIVE_DATASET_ID and s.initial_cash == 5000
    assert pd.Timestamp(s.start_utc) == start and pd.Timestamp(s.load_start_utc) < start
    with pytest.raises(Unsupported):
        book.open_spec(src, start + pd.Timedelta(hours=3), 5000)
    with pytest.raises(Unsupported):
        book.open_spec(src, start, 50)
    bad = dict(src, recipe=dict(src["recipe"], name="changed"))
    with pytest.raises(Unsupported):
        book.open_spec(bad, start, 5000)
    with pytest.raises(Unsupported):
        book.open_spec(dict(src, engine_version="old"), start, 5000)


def test_started_at_is_next_midnight() -> None:
    assert book.started_at(pd.Timestamp("2026-12-19 17:45", tz="UTC").to_pydatetime()) == pd.Timestamp("2026-12-20", tz="UTC")


def test_fetch_closed_pages_and_drops_the_forming_bar() -> None:
    since = pd.Timestamp("2026-12-01", tz="UTC")
    now = pd.Timestamp("2026-12-03 05:20", tz="UTC")
    calls: list[str] = []

    def fetch(url: str) -> bytes:
        calls.append(url)
        start_ms = int(url.split("startTime=")[1].split("&")[0])
        t = pd.Timestamp(start_ms, unit="ms", tz="UTC")
        rows = []
        for i in range(30):          # pretend a page holds 30 bars, incl. the forming one
            ot = t + pd.Timedelta(hours=i)
            if ot > now:
                break
            rows.append([int(ot.timestamp() * 1000), "1", "2", "0.5", "1.5", "10", 0, "0", 0, "0", "0", "0"])
        return json.dumps(rows).encode()

    old = live.PAGE
    live.PAGE = 30
    try:
        df = live.fetch_closed(since, now, fetch)
    finally:
        live.PAGE = old
    assert df.index[0] == since and df.index[-1] == pd.Timestamp("2026-12-03 04:00", tz="UTC")
    assert len(df) == 2 * 24 + 5 and df.index.is_unique and len(calls) == 2


# ---- Paper vs replay ---------------------------------------------------------------------------

def _zip_day(df: pd.DataFrame) -> bytes:
    import io
    import zipfile
    rows = "\n".join(f"{int(t.timestamp() * 1000)},{r.open},{r.high},{r.low},{r.close},{r.volume},0,0,0,0,0,0"
                     for t, r in zip(df.index, df.itertuples(), strict=True))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo("d.csv", date_time=(2026, 1, 1, 0, 0, 0)), rows)
    return buf.getvalue()


def test_report_identical_and_price_data() -> None:
    from trading.paper_runs import compare
    spec, h1 = paper_case()
    seen_at = pd.Series(h1.index + pd.Timedelta(hours=1, seconds=40), index=h1.index)
    same = compare.report(spec, h1, seen_at, h1, day(30))
    assert same["cause"] == "identical" and same["bars"]["differ"] == 0 and same["equity"]["gap"] == 0
    assert same["seen_lag_seconds"]["max"] == 40 and same["seen_lag_seconds"]["late"] == 0
    archive = h1.copy()
    archive.loc[day(21, 10), "low"] = 105.0            # the archive says the stop never hit
    other = compare.report(spec, h1, seen_at, archive, day(25))
    assert other["cause"] == "price_data" and other["bars"]["differ"] == 0 and other["bars_differ_to_date"] == 1
    assert other["equity"]["gap"] != 0
    on_day = compare.report(spec, h1, seen_at, archive, day(21))
    assert on_day["bars"]["differ"] == 1 and on_day["bars"]["max_abs_diff"] == 10.0
    assert "sell:2024-01-22T10:00:00Z" in on_day["events"]["differ"]


def test_day_archive_verifies_and_never_reads_c2(tmp_path) -> None:
    import hashlib

    from trading.paper_runs import compare
    df = bars([100.0])
    blob = _zip_day(df)
    served: dict[str, bytes] = {}

    def fetch(url: str) -> bytes | None:
        return served.get(url.rsplit("/", 1)[1])
    arc = compare.DayArchive(tmp_path, fetch)
    d = pd.Timestamp("2026-12-21", tz="UTC")
    assert arc.day(d) is None                            # not published yet
    served["BTCUSDT-1h-2026-12-21.zip"] = blob
    served["BTCUSDT-1h-2026-12-21.zip.CHECKSUM"] = b"0" * 64 + b"  x"
    with pytest.raises(compare.ArchiveError):
        arc.day(d)
    served["BTCUSDT-1h-2026-12-21.zip.CHECKSUM"] = hashlib.sha256(blob).hexdigest().encode() + b"  x"
    got = arc.day(d)
    assert got is not None and len(got) == 24
    with pytest.raises(compare.ArchiveError):
        arc.day(pd.Timestamp("2026-10-31", tz="UTC"))
