"""trading.price_alerts on a throwaway local PostgreSQL (price-alerts-plan.md): fires once, forward only."""

import asyncio
from decimal import Decimal

import pytest

from api.price_alerts import MAX_ACTIVE, NewAlert, PgAlertStore
from tests.integration.test_migrations import db  # noqa: F401  (module-scoped local PostgreSQL fixture)
from trading.price_alerts.watcher import Store

psycopg = pytest.importorskip("psycopg")
psycopg_pool = pytest.importorskip("psycopg_pool")


def test_alert_fires_once_and_only_moves_forward(db):  # noqa: F811
    dsn = f"host={db.info.host} user={db.info.user} dbname={db.info.dbname}"

    async def web(fn):
        async with psycopg_pool.AsyncConnectionPool(dsn, open=False) as pool:
            return await fn(PgAlertStore(pool))

    a1 = asyncio.run(web(lambda s: s.add(NewAlert(symbol="BTCUSDT", direction="above", target=Decimal("100000"), note="n"), "web:x")))
    a2 = asyncio.run(web(lambda s: s.add(NewAlert(symbol="ETHUSDT", direction="below", target=Decimal("3000")), "web:x")))
    store = Store(db)
    assert [a.id for a in store.pending()] == [a1, a2]

    fired = store.trigger(a1, Decimal("100010.5"))
    assert fired is not None and fired.status == "triggered" and fired.trigger_price == Decimal("100010.5")
    assert store.trigger(a1, Decimal("100020")) is None                     # never twice
    assert [a.id for a in store.pending()] == [a1, a2]                      # a1 still waits for Telegram
    store.notify_failed(a1, "HTTP 502")
    store.notified(a1)
    assert [a.id for a in store.pending()] == [a2]

    assert asyncio.run(web(lambda s: s.cancel(a2))) is True
    assert asyncio.run(web(lambda s: s.cancel(a2))) is False
    assert store.trigger(a2, Decimal("2900")) is None                       # cancelled first: not sent
    rows, watcher = asyncio.run(web(lambda s: s.rows()))
    assert [r["status"] for r in rows] == ["cancelled", "triggered"] and watcher is None

    store.beat("vm", fired.created_at, {"BTCUSDT": Decimal("97000")}, None, None)
    store.beat("vm", fired.created_at, {"BTCUSDT": Decimal("97001")}, None, "x")
    _, watcher = asyncio.run(web(lambda s: s.rows()))
    assert watcher["prices"] == {"BTCUSDT": "97001"} and watcher["last_error"] == "x"

    for sql in ("update trading.price_alerts set target = 1 where id = %s",
                "update trading.price_alerts set status = 'active', triggered_at = null, trigger_price = null where id = %s",
                "update trading.price_alerts set notified_at = now() where id = %s",
                "delete from trading.price_alerts where id = %s"):
        with pytest.raises(psycopg.errors.RaiseException):
            db.execute(sql, (a1,))
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("insert into trading.price_alerts (symbol, direction, target, created_by) values ('DOGEUSDT', 'above', 1, 'x')")
    with pytest.raises(psycopg.errors.CheckViolation):
        a3 = db.execute("insert into trading.price_alerts (symbol, direction, target, created_by) "
                        "values ('BTCUSDT', 'above', 1, 'x') returning id").fetchone()[0]
        db.execute("update trading.price_alerts set status = 'triggered' where id = %s", (a3,))   # no price or time


def test_at_most_max_active(db):  # noqa: F811
    dsn = f"host={db.info.host} user={db.info.user} dbname={db.info.dbname}"
    active = db.execute("select count(*) from trading.price_alerts where status = 'active'").fetchone()[0]

    async def fill():
        async with psycopg_pool.AsyncConnectionPool(dsn, open=False) as pool:
            s = PgAlertStore(pool)
            got = [await s.add(NewAlert(symbol="BTCUSDT", direction="below", target=Decimal("1")), "web:x")
                   for _ in range(MAX_ACTIVE - active + 1)]
            return got
    got = asyncio.run(fill())
    assert None not in got[:-1] and got[-1] is None
