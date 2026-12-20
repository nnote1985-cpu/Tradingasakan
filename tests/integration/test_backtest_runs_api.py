"""Backtest runs: API, job queue and research worker on a throwaway local PostgreSQL."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from api.backtest_runs import PgRunStore
from api.main import create_app
from api.profile_drafts import PgDraftStore
from tests.integration.test_migrations import db  # noqa: F401  (module-scoped local PostgreSQL fixture)
from tests.integration.test_profile_drafts import VIEWER, Roles, Verifier, headers
from tests.unit.test_backtest_runs import FakeArchive
from trading.backtest_runs import worker
from trading.backtest_runs.dataset import DatasetError, MonthCache
from trading.config import Settings

psycopg_pool = pytest.importorskip("psycopg_pool")

RUNS = "/api/v1/backtest-runs"
DRAFT = {"name": "SMA10 daily", "timeframe": "1d",
         "entry": {"number": 7, "version": "1.0", "timeframe": "1d", "params": {"sma": 10}},
         "stop_loss": {"kind": "fixed_percent", "atr_period": None, "atr_multiple": None, "percent": 10},
         "risk_per_trade_percent": 2, "max_exposure_percent": 100}


@pytest.fixture
def rig(db):  # noqa: F811
    db.execute("truncate trading.paper_compare_days, trading.paper_daily, trading.paper_events, trading.paper_runs, "
               "trading.backtest_runs, trading.bot_profile_drafts")
    pool = psycopg_pool.AsyncConnectionPool(db.info.dsn, open=False)
    app = create_app(Settings(), Verifier(), Roles(), drafts=PgDraftStore(pool), backtest_runs=PgRunStore(pool))
    app.router.on_startup.append(pool.open)
    app.router.on_shutdown.append(pool.close)
    with TestClient(app) as client:
        draft = client.post("/api/v1/bot-profile-drafts", headers=headers(), json={"profile": DRAFT}).json()
        yield client, db, draft


def ask(draft, **over):
    return {"request_id": str(uuid4()), "profile_id": draft["profile_id"], "revision": draft["revision"],
            "profile_hash": draft["hash"], "start_utc": "2024-01-01T00:00:00Z", "end_utc": "2024-03-01T00:00:00Z", **over}


def work(conn, tmp: Path, runner=None) -> bool:
    cache = MonthCache(tmp, FakeArchive())
    return worker.process_one(conn, "test:1", cache, "abc1234", **({"runner": runner} if runner else {}))


def test_roles_queue_idempotency_and_refusals(rig):
    client, conn, draft = rig
    body = ask(draft)
    assert client.post(RUNS, json=body).status_code == 401
    assert client.post(RUNS, headers=headers(VIEWER), json=body).status_code == 403
    assert client.get(f"{RUNS}/options", headers=headers(VIEWER)).json()["can_run"] is False
    first = client.post(RUNS, headers=headers(), json=body)
    assert first.status_code == 202 and first.json()["status"] == "queued" and first.json()["created"] is True
    again = client.post(RUNS, headers=headers(), json=body)                   # retried request: same run
    assert again.json()["run_id"] == first.json()["run_id"] and again.json()["created"] is False
    changed = client.post(RUNS, headers=headers(), json={**body, "initial_cash": 5000})
    assert changed.status_code == 409
    assert client.post(RUNS, headers=headers(), json=ask(draft, profile_hash="0" * 64)).status_code == 409
    assert client.post(RUNS, headers=headers(), json=ask(draft, revision=9)).status_code == 404
    c2 = client.post(RUNS, headers=headers(), json=ask(draft, end_utc="2026-02-01T00:00:00Z"))
    assert c2.status_code == 422 and "C2" in c2.json()["message"]
    assert client.post(RUNS, headers=headers(), json={**ask(draft), "recipe": {}}).status_code == 422   # no recipe from the browser
    assert conn.execute("select count(*) from trading.backtest_runs").fetchone()[0] == 1
    listed = client.get(RUNS, headers=headers(VIEWER)).json()
    assert [i["run_id"] for i in listed["items"]] == [first.json()["run_id"]] and listed["items"][0]["name"] == "SMA10 daily"


def test_worker_runs_and_api_serves_the_result(rig, tmp_path):
    client, conn, draft = rig
    run_id = client.post(RUNS, headers=headers(), json=ask(draft)).json()["run_id"]
    assert client.get(f"{RUNS}/{run_id}/trades", headers=headers(VIEWER)).status_code == 404     # not finished yet
    assert work(conn, tmp_path) is True
    assert work(conn, tmp_path) is False                                                       # queue empty
    got = client.get(f"{RUNS}/{run_id}", headers=headers(VIEWER)).json()
    assert got["status"] == "succeeded", got["error"]
    assert got["git_commit"] == "abc1234" and got["attempts"] == 1
    assert got["spec"]["recipe"]["entry"]["params"] == {"sma": 10} and got["spec"]["revision"] == 1
    assert got["data"]["files"][0]["month"] == "2023-08" and got["summary"]["days"] == 60
    assert client.get(f"{RUNS}/{run_id}/trades", headers=headers(VIEWER)).json()["total"] == 0
    eq = client.get(f"{RUNS}/{run_id}/equity", headers=headers(VIEWER)).json()["points"]
    assert len(eq) == 60 and eq[0]["strategy_drawdown"] == 0
    raw = conn.execute("select result_gz from trading.backtest_runs where run_id = %s", (UUID(run_id),)).fetchone()[0]
    assert len(raw) < 20_000 and json.loads(gzip.decompress(raw))["checksum"] == got["result_checksum"]
    # a new draft revision does not touch the old run
    client.post("/api/v1/bot-profile-drafts", headers=headers(),
                json={"profile_id": draft["profile_id"], "expected_revision": 1, "profile": {**DRAFT, "risk_per_trade_percent": 5}})
    assert client.get(f"{RUNS}/{run_id}", headers=headers(VIEWER)).json()["spec"]["recipe"]["risk_per_trade_percent"] == 2
    # finished runs and frozen specs cannot change
    with pytest.raises(Exception, match="finished"):
        conn.execute("update trading.backtest_runs set error = 'x' where run_id = %s", (UUID(run_id),))
    with pytest.raises(Exception, match="delete"):
        conn.execute("delete from trading.backtest_runs")


def test_failed_run_shows_its_reason_and_no_half_report(rig, tmp_path):
    client, conn, draft = rig
    run_id = client.post(RUNS, headers=headers(), json=ask(draft)).json()["run_id"]

    def broken(spec, cache):
        raise DatasetError("ข้อมูลขาด 72 hours")
    assert work(conn, tmp_path, broken) is True
    got = client.get(f"{RUNS}/{run_id}", headers=headers(VIEWER)).json()
    assert got["status"] == "failed" and "72 hours" in got["error"] and got["summary"] is None
    assert client.get(f"{RUNS}/{run_id}/equity", headers=headers(VIEWER)).status_code == 404


def test_expired_lease_is_retried_then_given_up(rig, tmp_path):
    client, conn, draft = rig
    run_id = UUID(client.post(RUNS, headers=headers(), json=ask(draft)).json()["run_id"])
    conn.execute("update trading.backtest_runs set status = 'running', attempts = 1, lease_owner = 'dead:1', "
                 "lease_until = now() - interval '1 minute' where run_id = %s", (run_id,))
    assert work(conn, tmp_path) is True                                   # re-claimed after the dead worker
    assert conn.execute("select status, attempts from trading.backtest_runs where run_id = %s", (run_id,)).fetchone() == ("succeeded", 2)
    other = UUID(client.post(RUNS, headers=headers(), json=ask(draft)).json()["run_id"])
    conn.execute("update trading.backtest_runs set status = 'running', attempts = 3, lease_owner = 'dead:1', "
                 "lease_until = now() - interval '1 minute' where run_id = %s", (other,))
    assert work(conn, tmp_path) is False
    status, error = conn.execute("select status, error from trading.backtest_runs where run_id = %s", (other,)).fetchone()
    assert status == "failed" and "3" in error
    queued = UUID(client.post(RUNS, headers=headers(), json=ask(draft)).json()["run_id"])
    with pytest.raises(Exception, match="frozen"):
        conn.execute("update trading.backtest_runs set spec = jsonb_set(spec, '{initial_cash}', '1') where run_id = %s", (queued,))


def test_draft_revisions_for_choosing_what_to_run(rig):
    client, _, draft = rig
    client.post("/api/v1/bot-profile-drafts", headers=headers(),
                json={"profile_id": draft["profile_id"], "expected_revision": 1, "profile": {**DRAFT, "name": "v2"}})
    items = client.get(f"/api/v1/bot-profile-drafts/{draft['profile_id']}/revisions", headers=headers(VIEWER)).json()["items"]
    assert [(i["revision"], i["profile"]["name"]) for i in items] == [(2, "v2"), (1, "SMA10 daily")] and items[1]["hash"] == draft["hash"]
    assert client.get(f"/api/v1/bot-profile-drafts/{uuid4()}/revisions", headers=headers(VIEWER)).status_code == 404
