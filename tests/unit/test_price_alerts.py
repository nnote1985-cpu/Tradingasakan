"""Price alerts (docs/price-alerts-plan.md): the watcher fires each alert once and tells Telegram; the API sets,
lists and cancels them for operators only."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.price_alerts import MAX_ACTIVE, NewAlert
from tests.unit.test_futures_orders import OPERATOR, VIEWER, Roles, Verifier
from trading.config import Settings
from trading.price_alerts import watcher as w

T0 = datetime(2027, 1, 2, 11, 0, tzinfo=UTC)


class FakeStore:
    def __init__(self, alerts=()):
        self.rows = {a.id: a for a in alerts}
        self.notified_list: list[int] = []
        self.errors: list[tuple[int, str]] = []
        self.beats: list[dict] = []
        self.conn = self

    def close(self):
        pass

    def pending(self):
        return [a for a in self.rows.values() if a.status == "active" or (a.status == "triggered" and a.id not in self.notified_list)]

    def trigger(self, alert_id, price):
        a = self.rows[alert_id]
        if a.status != "active":
            return None
        a = w.Alert(a.id, a.symbol, a.direction, a.target, a.note, a.created_at, "triggered", T0, price)
        self.rows[alert_id] = a
        return a

    def notified(self, alert_id):
        self.notified_list.append(alert_id)

    def notify_failed(self, alert_id, error):
        self.errors.append((alert_id, error))

    def beat(self, host, started_at, prices, price_at, error):
        self.beats.append({"prices": dict(prices), "error": error})



class Sink:
    def __init__(self, fail=False):
        self.sent: list[str] = []
        self.fail = fail

    def send(self, text):
        if self.fail:
            raise RuntimeError("telegram send failed: HTTP 502")
        self.sent.append(text)


def alert(i, direction="above", target="100000", symbol="BTCUSDT", note=""):
    return w.Alert(i, symbol, direction, Decimal(target), note, T0 - timedelta(hours=1))


def make(alerts, prices, sink=None):
    store = FakeStore(alerts)
    seq = list(prices)

    def fetch(symbols):
        p = seq.pop(0) if len(seq) > 1 else seq[0]
        if isinstance(p, Exception):
            raise p
        return {s: Decimal(p[s]) for s in symbols if s in p}
    return w.Watcher(store, sink or Sink(), fetch=fetch, now=lambda: T0, log=lambda m: None), store


def test_reached_is_inclusive_on_both_sides():
    assert w.reached("above", Decimal("100"), Decimal("100")) and w.reached("above", Decimal("100"), Decimal("101"))
    assert not w.reached("above", Decimal("100"), Decimal("99.99"))
    assert w.reached("below", Decimal("100"), Decimal("100")) and not w.reached("below", Decimal("100"), Decimal("100.01"))


def test_fires_once_when_target_reached_and_says_so_in_thai():
    watcher, store = make([alert(1, note="แนวต้าน"), alert(2, "below", "90000")],
                          [{"BTCUSDT": "99999"}, {"BTCUSDT": "100000.5"}, {"BTCUSDT": "100001"}])
    watcher.cycle(0)
    assert store.notified_list == [] and set(watcher.active) == {1, 2}
    watcher.cycle(3)
    assert store.notified_list == [1] and set(watcher.active) == {2}
    text = watcher.sink.sent[0]
    assert "BTCUSDT" in text and "ขึ้นแตะ ≥ 100,000.00" in text and "100,000.50" in text and "โน้ต: แนวต้าน" in text
    assert "18:00:00" in text                          # Bangkok time
    watcher.cycle(6)
    assert len(watcher.sink.sent) == 1                  # never twice


def test_cancelled_on_the_web_in_the_meantime_is_not_sent():
    watcher, store = make([alert(1)], [{"BTCUSDT": "100500"}])
    watcher.reload(0)
    store.rows[1] = w.Alert(1, "BTCUSDT", "above", Decimal("100000"), "", T0, "cancelled")
    watcher.check_prices(1)
    assert watcher.sink.sent == [] and store.notified_list == []


def test_failed_send_is_kept_and_retried_on_reload():
    sink = Sink(fail=True)
    watcher, store = make([alert(1)], [{"BTCUSDT": "100500"}], sink)
    watcher.cycle(0)
    assert store.rows[1].status == "triggered" and store.errors and "502" in store.errors[0][1]
    sink.fail = False
    watcher.cycle(w.ALERTS_EVERY_S + 1)
    assert store.notified_list == [1] and len(sink.sent) == 1 and "100,500.00" in sink.sent[0]


def test_no_alerts_means_only_a_heartbeat_a_minute():
    calls = []
    watcher, store = make([], [{"BTCUSDT": "97000"}])
    inner = watcher.fetch
    watcher.fetch = lambda s: calls.append(list(s)) or inner(s)
    for t in range(0, 120, 3):
        watcher.cycle(t)
    assert calls == [["BTCUSDT"], ["BTCUSDT"]] and len(store.beats) == 2 and store.beats[0]["prices"] == {"BTCUSDT": Decimal("97000")}


def test_price_outage_warns_once_then_recovers():
    seq = [w.PriceError("price fetch failed: timeout")] * 200 + [{"BTCUSDT": "95000"}]
    watcher, _ = make([alert(1)], seq)
    t = 0.0
    while seq and t < 700:
        watcher.cycle(t)
        t += 3
    warns = [m for m in watcher.sink.sent if "อ่านราคาจาก Binance ไม่ได้" in m]
    assert len(warns) == 1 and any("อ่านราคาได้แล้ว" in m for m in watcher.sink.sent)


def test_fetch_prices_parses_and_checks():
    got = w.fetch_prices(["BTCUSDT", "ETHUSDT"], get=lambda url: (
        b'[{"symbol":"BTCUSDT","price":"97000.10"},{"symbol":"ETHUSDT","price":"3400.5"}]' if "ETHUSDT" in url else b""))
    assert got == {"BTCUSDT": Decimal("97000.10"), "ETHUSDT": Decimal("3400.5")}
    with pytest.raises(w.PriceError):
        w.fetch_prices(["BTCUSDT", "ETHUSDT"], get=lambda url: b'[{"symbol":"BTCUSDT","price":"1"}]')
    with pytest.raises(w.PriceError):
        w.fetch_prices(["BTCUSDT"], get=lambda url: (_ for _ in ()).throw(OSError("down")))


# --- API --------------------------------------------------------------------

class ApiStore:
    def __init__(self):
        self.alerts: list[dict] = []

    async def rows(self):
        return list(reversed(self.alerts)), {"host": "vm", "started_at": T0, "seen_at": datetime.now(UTC), "prices": {"BTCUSDT": "97000"},
                                             "price_at": T0, "last_error": None}

    async def add(self, a: NewAlert, actor):
        if sum(x["status"] == "active" for x in self.alerts) >= MAX_ACTIVE:
            return None
        self.alerts.append({"id": len(self.alerts) + 1, "symbol": a.symbol, "direction": a.direction, "target": a.target, "note": a.note,
                            "created_by": actor, "created_at": T0, "status": "active"})
        return len(self.alerts)

    async def cancel(self, alert_id):
        for x in self.alerts:
            if x["id"] == alert_id and x["status"] == "active":
                x["status"] = "cancelled"
                return True
        return False


def h(user=OPERATOR):
    return {"Authorization": f"Bearer {user}"}


def test_api_set_list_cancel_operator_only():
    store = ApiStore()
    c = TestClient(create_app(Settings(), Verifier(), Roles(), price_alerts=store))
    body = {"symbol": "BTCUSDT", "direction": "above", "target": "100000", "note": "  แนวต้าน  "}
    assert c.post("/api/v1/price-alerts", json=body, headers=h(VIEWER)).status_code == 403
    r = c.post("/api/v1/price-alerts", json=body, headers=h())
    assert r.status_code == 200 and r.json() == {"id": 1}
    assert store.alerts[0]["note"] == "แนวต้าน" and store.alerts[0]["created_by"] == f"web:{OPERATOR}"
    v = c.get("/api/v1/price-alerts", headers=h(VIEWER)).json()
    assert v["available"] and not v["can_edit"] and v["alerts"][0]["target"] == "100000" and v["watcher"]["stale"] is False
    assert c.post("/api/v1/price-alerts/1/cancel", headers=h(VIEWER)).status_code == 403
    assert c.post("/api/v1/price-alerts/1/cancel", headers=h()).json()["status"] == "cancelled"
    again = c.post("/api/v1/price-alerts/1/cancel", headers=h())
    assert again.status_code == 409 and again.json()["code"] == "not_active"


def test_api_refuses_bad_input_and_too_many():
    store = ApiStore()
    c = TestClient(create_app(Settings(), Verifier(), Roles(), price_alerts=store))
    ok = {"symbol": "BTCUSDT", "direction": "below", "target": "90000"}
    for bad in ({**ok, "symbol": "DOGEUSDT"}, {**ok, "direction": "cross"}, {**ok, "target": "0"}, {**ok, "note": "x" * 201}):
        assert c.post("/api/v1/price-alerts", json=bad, headers=h()).status_code == 422
    for _ in range(MAX_ACTIVE):
        assert c.post("/api/v1/price-alerts", json=ok, headers=h()).status_code == 200
    r = c.post("/api/v1/price-alerts", json=ok, headers=h())
    assert r.status_code == 409 and r.json()["code"] == "too_many_alerts"


def test_api_before_migration_says_unavailable():
    c = TestClient(create_app(Settings(), Verifier(), Roles()))
    assert c.get("/api/v1/price-alerts", headers=h()).json()["available"] is False
    r = c.post("/api/v1/price-alerts", json={"symbol": "BTCUSDT", "direction": "above", "target": "1"}, headers=h())
    assert r.status_code == 503
