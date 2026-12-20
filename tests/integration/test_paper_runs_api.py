"""Paper books: API, runner restarts, divergence and table guards on a throwaway PostgreSQL."""

from __future__ import annotations

import json
import math
from uuid import UUID, uuid4

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api.backtest_runs import PgRunStore
from api.main import create_app
from api.paper_runs import PgPaperStore
from api.profile_drafts import PgDraftStore
from tests.integration.test_backtest_runs_api import DRAFT, RUNS, ask, work
from tests.integration.test_migrations import db  # noqa: F401  (module-scoped local PostgreSQL fixture)
from tests.integration.test_profile_drafts import VIEWER, Roles, Verifier, headers
from trading.config import Settings
from trading.paper_runs import runner as paper_runner

psycopg_pool = pytest.importorskip("psycopg_pool")
PAPER = "/api/v1/paper-runs"


def price(t: pd.Timestamp) -> float:
    h = t.timestamp() / 3600
    return 100 + 20 * math.sin(h / 60) + 3 * math.sin(h / 7)


def fake_rest(now: pd.Timestamp):
    def fetch(url: str) -> bytes:
        start = pd.Timestamp(int(url.split("startTime=")[1].split("&")[0]), unit="ms", tz="UTC")
        rows = []
        for i in range(paper_runner.live.PAGE):
            t = start + pd.Timedelta(hours=i)
            if t > now:
                break
            o, c = price(t), price(t + pd.Timedelta(hours=1))
            rows.append([int(t.timestamp() * 1000), o, max(o, c) + 0.5, min(o, c) - 0.5, c, 10.0, 0, 0, 0, 0, 0, 0])
        return json.dumps(rows).encode()
    return fetch


class FakeDays:
    """The archive agrees with what the book saw, except where ``edits`` says otherwise."""
    def __init__(self, upto: pd.Timestamp, edits: dict[pd.Timestamp, float] | None = None) -> None:
        self.upto, self.edits = upto, edits or {}

    def day(self, d: pd.Timestamp) -> pd.DataFrame | None:
        if d + pd.Timedelta(days=1) > self.upto:
            return None
        idx = pd.date_range(d, periods=24, freq="1h")
        rows = []
        for t in idx:
            o, c = price(t), self.edits.get(t, price(t + pd.Timedelta(hours=1)))
            rows.append({"open": o, "high": max(o, c) + 0.5, "low": min(o, c) - 0.5, "close": c, "volume": 10.0})
        return pd.DataFrame(rows, index=idx)


@pytest.fixture
def rig(db, tmp_path):  # noqa: F811
    db.execute("truncate trading.paper_compare_days, trading.paper_daily, trading.paper_events, trading.paper_bars, "
               "trading.paper_runs, trading.backtest_runs, trading.bot_profile_drafts")
    pool = psycopg_pool.AsyncConnectionPool(db.info.dsn, open=False)
    app = create_app(Settings(), Verifier(), Roles(), drafts=PgDraftStore(pool), backtest_runs=PgRunStore(pool),
                     paper_runs=PgPaperStore(pool))
    app.router.on_startup.append(pool.open)
    app.router.on_shutdown.append(pool.close)
    with TestClient(app) as client:
        draft = client.post("/api/v1/bot-profile-drafts", headers=headers(), json={"profile": DRAFT}).json()
        run_id = client.post(RUNS, headers=headers(), json=ask(draft)).json()["run_id"]
        assert work(db, tmp_path) is True
        yield client, db, run_id, draft


def counts(conn) -> tuple[int, int, int]:
    return tuple(conn.execute(f"select count(*) from trading.{t}").fetchone()[0]  # type: ignore[return-value]
                 for t in ("paper_events", "paper_daily", "paper_bars"))


def cycle(conn, now: pd.Timestamp, r: paper_runner.Runner | None = None) -> paper_runner.Runner:
    r = r or paper_runner.Runner(paper_runner.Store(conn), fetch=fake_rest(now), log=lambda m: None,
                                 archive=FakeDays(now))  # type: ignore[arg-type]
    r.archive = FakeDays(now)  # type: ignore[assignment]
    r.fetch = fake_rest(now)
    r.cycle(now, 0.0)
    return r


def test_open_step_restart_and_stop(rig):
    client, conn, run_id, draft = rig
    body = {"request_id": str(uuid4()), "source_run_id": run_id, "initial_cash": 5000}
    assert client.post(PAPER, headers=headers(VIEWER), json=body).status_code == 403
    first = client.post(PAPER, headers=headers(), json=body)
    assert first.status_code == 202 and first.json()["created"] is True
    assert client.post(PAPER, headers=headers(), json=body).json()["paper_id"] == first.json()["paper_id"]   # retried
    assert client.post(PAPER, headers=headers(), json={**body, "initial_cash": 6000}).status_code == 409
    assert client.post(PAPER, headers=headers(), json={**body, "request_id": str(uuid4()), "recipe": {}}).status_code == 422
    pid = first.json()["paper_id"]
    got = client.get(f"{PAPER}/{pid}", headers=headers(VIEWER)).json()
    start = pd.Timestamp(got["start_at"])
    assert start == start.floor("1D") and start > pd.Timestamp.now(tz="UTC")
    assert got["spec"]["recipe"]["entry"]["params"] == {"sma": 10} and got["spec"]["dataset_id"].endswith("live-v1")
    assert got["status"] == "running" and got["state"] is None

    # before the start: warm-up bars are stored, nothing is stepped
    r = cycle(conn, start - pd.Timedelta(hours=5, minutes=-1))
    ev, daily, nbars = counts(conn)
    assert ev == 0 and daily == 0 and nbars > 24 * 10

    now = start + pd.Timedelta(days=12, minutes=2)
    r = cycle(conn, now, r)
    ev, daily, nbars = counts(conn)
    assert daily == 12 and ev >= 12
    got = client.get(f"{PAPER}/{pid}", headers=headers(VIEWER)).json()
    assert pd.Timestamp(got["last_end"]) == now.floor("1h") and got["last_error"] is None
    assert got["state"]["cash"] > 0 and got["summary"]["days"] >= 12
    kinds = {e["kind"] for e in client.get(f"{PAPER}/{pid}/events", headers=headers(VIEWER)).json()["items"]}
    assert "decision" in kinds and "buy" in kinds
    decisions = client.get(f"{PAPER}/{pid}/events?kind=decision", headers=headers(VIEWER)).json()["items"]
    assert len(decisions) == 12 and all(d["payload"]["action"] in ("buy", "sell") or d["payload"]["reason"] for d in decisions)
    pts = client.get(f"{PAPER}/{pid}/daily", headers=headers(VIEWER)).json()["points"]
    assert len(pts) == 12 and all(abs(p["cash"] + p["qty"] * p["close"] - p["equity"]) < 1e-6 for p in pts)

    # restart at the same time: a fresh runner adds nothing
    before = counts(conn)
    cycle(conn, now)
    assert counts(conn) == before
    # one more hour: only additions
    cycle(conn, now + pd.Timedelta(hours=1))
    after = counts(conn)
    assert after[0] >= before[0] and after[2] == before[2] + 1

    # stop from the web; the runner leaves it alone
    assert client.post(f"{PAPER}/{pid}/stop", headers=headers(VIEWER), json={}).status_code == 403
    stopped = client.post(f"{PAPER}/{pid}/stop", headers=headers(), json={"reason": "ทดสอบ"}).json()
    assert stopped["status"] == "stopped" and stopped["changed"] is True
    frozen = counts(conn)
    cycle(conn, now + pd.Timedelta(days=2))
    assert counts(conn)[:2] == frozen[:2]


def test_changed_past_stops_the_book_as_diverged(rig):
    client, conn, run_id, draft = rig
    pid = client.post(PAPER, headers=headers(), json={"source_run_id": run_id}).json()["paper_id"]
    start = pd.Timestamp(client.get(f"{PAPER}/{pid}", headers=headers(VIEWER)).json()["start_at"])
    cycle(conn, start + pd.Timedelta(days=5, minutes=2))
    conn.execute("alter table trading.paper_events disable trigger paper_events_append_only")
    try:
        conn.execute("update trading.paper_events set payload = payload || '{\"reason\": \"edited\"}' "
                     "where paper_id = %s and kind = 'decision'", (UUID(pid),))
    finally:
        conn.execute("alter table trading.paper_events enable trigger paper_events_append_only")
    cycle(conn, start + pd.Timedelta(days=6, minutes=2))
    got = client.get(f"{PAPER}/{pid}", headers=headers(VIEWER)).json()
    assert got["status"] == "diverged" and "edited" in got["stop_reason"]


def test_refusals_and_table_guards(rig):
    client, conn, run_id, draft = rig
    assert client.post(PAPER, headers=headers(), json={"source_run_id": str(uuid4())}).status_code == 404
    queued = client.post(RUNS, headers=headers(), json=ask(draft)).json()["run_id"]
    refused = client.post(PAPER, headers=headers(), json={"source_run_id": queued})
    assert refused.status_code == 422
    pid = UUID(client.post(PAPER, headers=headers(), json={"source_run_id": run_id}).json()["paper_id"])
    with pytest.raises(Exception, match="frozen"):
        conn.execute("update trading.paper_runs set initial_cash = 1 where paper_id = %s", (pid,))
    with pytest.raises(Exception, match="delete"):
        conn.execute("delete from trading.paper_runs")
    conn.execute("insert into trading.paper_bars (open_time, open, high, low, close, volume, seen_at) "
                 "values ('2026-12-01T00:00Z', 1, 2, 0.5, 1.5, 1, '2026-12-01T01:00Z')")
    with pytest.raises(Exception, match="append-only"):
        conn.execute("update trading.paper_bars set close = 2")
    with pytest.raises(Exception):  # noqa: B017  (a bar cannot be stored before it closed)
        conn.execute("insert into trading.paper_bars (open_time, open, high, low, close, volume, seen_at) "
                     "values ('2026-12-02T00:00Z', 1, 2, 0.5, 1.5, 1, '2026-12-02T00:30Z')")
    client.post(f"{PAPER}/{pid}/stop", headers=headers(), json={})
    with pytest.raises(Exception, match="cannot change"):
        conn.execute("update trading.paper_runs set status = 'running', stopped_at = null where paper_id = %s", (pid,))


def test_paper_vs_replay_reports(rig):
    client, conn, run_id, _ = rig
    pid = client.post(PAPER, headers=headers(), json={"source_run_id": run_id}).json()["paper_id"]
    start = pd.Timestamp(client.get(f"{PAPER}/{pid}", headers=headers(VIEWER)).json()["start_at"])
    cycle(conn, start + pd.Timedelta(days=5, hours=2))
    days = client.get(f"{PAPER}/{pid}/compare", headers=headers(VIEWER)).json()["days"]
    assert [d["day"] for d in days] == [f"{start + pd.Timedelta(days=i):%Y-%m-%d}" for i in range(3)]    # 3 per cycle
    assert all(d["cause"] == "identical" and d["equity"]["gap"] == 0 for d in days)
    r = paper_runner.Runner(paper_runner.Store(conn), log=lambda m: None)
    r.archive = FakeDays(start + pd.Timedelta(days=5, hours=2), {start + pd.Timedelta(days=3, hours=5): 1.0})  # type: ignore[assignment]
    r.fetch = fake_rest(start + pd.Timedelta(days=5, hours=2))
    r.cycle(start + pd.Timedelta(days=5, hours=2), 0.0)
    days = client.get(f"{PAPER}/{pid}/compare", headers=headers(VIEWER)).json()["days"]
    assert len(days) == 5 and days[3]["bars"]["differ"] == 1 and days[3]["cause"] in ("identical", "price_data")
    assert days[4]["bars_differ_to_date"] == 1
