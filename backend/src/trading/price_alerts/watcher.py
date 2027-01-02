"""Price alert watcher: fires each active alert once, when the price reaches its target, and sends it to Telegram.

Its own process (``python -m trading.price_alerts.watcher``, systemd ``tradingasakan-alerts`` on the VM), never
a trading worker: public Binance spot prices only (no exchange keys), and it writes only
``trading.price_alerts`` and ``trading.price_alert_watcher``. The web page can be closed.

Loop: every ``PRICE_EVERY_S`` it reads the last spot price of the symbols that have an active alert (one
request, nothing when there is no alert). An ``above`` alert fires when price >= target, a ``below`` one
when price <= target. Firing is a conditional update (``status = 'active'``), so an alert cancelled on the
web a moment earlier, or a second watcher, can never send it twice; the Telegram message goes out after the
row says triggered. A send that fails keeps ``notified_at`` empty and is retried on the next reload.
Moves shorter than one price poll (a few seconds) can be missed.

Egress: the alert list is read every ``ALERTS_EVERY_S`` (a few rows) and the heartbeat row is written every
``BEAT_EVERY_S``; with no alert set, that is all it does.
"""

from __future__ import annotations

import json
import platform
import signal
import sys
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from psycopg.types.json import Jsonb

from trading.price_alerts import SYMBOLS
from trading.runtime.alerts import LOCAL_TZ, TelegramSink, mask

PRICE_URL = "https://data-api.binance.vision/api/v3/ticker/price"
PRICE_EVERY_S = 3.0
ALERTS_EVERY_S = 30.0
BEAT_EVERY_S = 60.0
PRICE_DOWN_WARN_S = 300.0      # tell Telegram once when prices have been unreadable this long


class PriceError(RuntimeError):
    pass


class Sink(Protocol):
    def send(self, text: str) -> None: ...


@dataclass(frozen=True)
class Alert:
    id: int
    symbol: str
    direction: str
    target: Decimal
    note: str
    created_at: datetime
    status: str = "active"
    triggered_at: datetime | None = None
    trigger_price: Decimal | None = None


def reached(direction: str, target: Decimal, price: Decimal) -> bool:
    return price >= target if direction == "above" else price <= target


def fmt_price(x: Decimal) -> str:
    q = Decimal("0.01") if abs(x) >= 1 else Decimal("0.000001")
    return f"{x.quantize(q):,}"


def message(a: Alert, price: Decimal, at: datetime) -> str:
    cond = "ขึ้นแตะ ≥" if a.direction == "above" else "ลงแตะ ≤"
    lines = [f"🔔 แจ้งเตือนราคา {a.symbol}",
             f"{cond} {fmt_price(a.target)}",
             f"ราคาตอนนี้ {fmt_price(price)} (Binance Spot)",
             f"เวลา {at.astimezone(LOCAL_TZ):%d/%m %H:%M:%S} น."]
    if a.note:
        lines.append(f"โน้ต: {a.note}")
    lines.append(f"ตั้งไว้เมื่อ {a.created_at.astimezone(LOCAL_TZ):%d/%m %H:%M} · แจ้งครั้งเดียว #{a.id}")
    return "\n".join(lines)


def fetch_prices(symbols: list[str], get: Callable[[str], bytes] | None = None) -> dict[str, Decimal]:
    """Last spot price for each symbol, in one request."""
    url = f"{PRICE_URL}?symbols={urllib.parse.quote(json.dumps(sorted(symbols), separators=(',', ':')))}"
    try:
        raw = (get or _http_get)(url)
        rows = json.loads(raw)
        out = {r["symbol"]: Decimal(str(r["price"])) for r in rows}
    except (OSError, ValueError, KeyError, TypeError, InvalidOperation) as e:
        raise PriceError(f"price fetch failed: {type(e).__name__}: {e}") from None
    if any(s not in out or out[s] <= 0 for s in symbols):
        raise PriceError(f"price fetch failed: missing symbol in {sorted(out)}")
    return out


def _http_get(url: str) -> bytes:
    import urllib.request

    with urllib.request.urlopen(url, timeout=10) as r:
        return bytes(r.read())


ALERT_COLS = "id, symbol, direction, target, note, created_at, status, triggered_at, trigger_price"


class Store:
    """The watcher's SQL. ``conn`` is a psycopg connection in autocommit mode."""

    def __init__(self, conn: Any) -> None:
        self.conn = conn

    def pending(self) -> list[Alert]:
        rows = self.conn.execute(f"select {ALERT_COLS} from trading.price_alerts "
                                 "where status = 'active' or (status = 'triggered' and notified_at is null) order by id").fetchall()
        return [Alert(*r) for r in rows]

    def trigger(self, alert_id: int, price: Decimal) -> Alert | None:
        row = self.conn.execute(f"update trading.price_alerts set status = 'triggered', triggered_at = now(), trigger_price = %s "
                                f"where id = %s and status = 'active' returning {ALERT_COLS}", (price, alert_id)).fetchone()
        return Alert(*row) if row else None

    def notified(self, alert_id: int) -> None:
        self.conn.execute("update trading.price_alerts set notified_at = now(), notify_error = null "
                          "where id = %s and notified_at is null", (alert_id,))

    def notify_failed(self, alert_id: int, error: str) -> None:
        self.conn.execute("update trading.price_alerts set notify_error = %s where id = %s and notified_at is null",
                          (error[:500], alert_id))

    def beat(self, host: str, started_at: datetime, prices: dict[str, Decimal], price_at: datetime | None, error: str | None) -> None:
        self.conn.execute(
            "insert into trading.price_alert_watcher (id, host, started_at, seen_at, prices, price_at, last_error) "
            "values (1, %s, %s, now(), %s, %s, %s) on conflict (id) do update set host = excluded.host, "
            "started_at = excluded.started_at, seen_at = excluded.seen_at, prices = excluded.prices, "
            "price_at = excluded.price_at, last_error = excluded.last_error",
            (host, started_at, Jsonb({k: str(v) for k, v in prices.items()}), price_at, error[:500] if error else None))


class Watcher:
    def __init__(self, store: Store, sink: Sink, host: str = "vm", fetch: Callable[[list[str]], dict[str, Decimal]] = fetch_prices,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC), log: Callable[[str], None] = print) -> None:
        self.store, self.sink, self.host, self.fetch, self.now, self.log = store, sink, host, fetch, now, log
        self.started_at = now()
        self.active: dict[int, Alert] = {}
        self.unsent: dict[int, Alert] = {}
        self.prices: dict[str, Decimal] = {}
        self.price_at: datetime | None = None
        self.price_error: str | None = None
        self.price_down_since: float | None = None
        self.price_down_told = False
        self.alerts_loaded = -1e18
        self.beaten = -1e18

    def reload(self, clock: float) -> None:
        active: dict[int, Alert] = {}
        unsent: dict[int, Alert] = {}
        for a in self.store.pending():
            (active if a.status == "active" else unsent)[a.id] = a
        self.active, self.unsent = active, unsent
        self.alerts_loaded = clock
        for a in list(self.unsent.values()):
            self.deliver(a, a.trigger_price or Decimal(0), a.triggered_at or self.now())

    def deliver(self, a: Alert, price: Decimal, at: datetime) -> None:
        try:
            self.sink.send(message(a, price, at))
        except Exception as e:  # noqa: BLE001  (network or Telegram error: retried on the next reload)
            err = mask(f"{type(e).__name__}: {e}")
            self.log(f"alert #{a.id}: telegram failed: {err}")
            self.store.notify_failed(a.id, err)
            self.unsent[a.id] = a
            return
        self.store.notified(a.id)
        self.unsent.pop(a.id, None)
        self.log(f"alert #{a.id} {a.symbol} {a.direction} {a.target} sent at {price}")

    def check_prices(self, clock: float) -> None:
        symbols = sorted({a.symbol for a in self.active.values()} | ({"BTCUSDT"} if clock - self.beaten >= BEAT_EVERY_S else set()))
        symbols = [s for s in symbols if s in SYMBOLS]
        try:
            prices = self.fetch(symbols)
        except PriceError as e:
            self.price_error = str(e)
            if self.price_down_since is None:
                self.price_down_since = clock
                self.log(str(e))
            if not self.price_down_told and clock - self.price_down_since >= PRICE_DOWN_WARN_S and self.active:
                self._tell(f"⚠️ ตัวเฝ้าราคาอ่านราคาจาก Binance ไม่ได้มา {int((clock - self.price_down_since) // 60)} นาที "
                           f"แจ้งเตือนราคาที่ตั้งไว้ {len(self.active)} รายการอาจมาช้า\n{e}")
                self.price_down_told = True
            return
        if self.price_down_since is not None:
            if self.price_down_told:
                self._tell("✅ ตัวเฝ้าราคาอ่านราคาได้แล้ว กลับมาเฝ้าตามปกติ")
            self.price_down_since, self.price_down_told, self.price_error = None, False, None
        now = self.now()
        self.prices.update(prices)
        self.price_at = now
        for a in list(self.active.values()):
            p = prices.get(a.symbol)
            if p is None or not reached(a.direction, a.target, p):
                continue
            self.active.pop(a.id, None)
            fired = self.store.trigger(a.id, p)
            if fired is None:          # cancelled on the web, or handled already
                continue
            self.deliver(fired, p, now)

    def _tell(self, text: str) -> None:
        try:
            self.sink.send(text)
        except Exception as e:  # noqa: BLE001
            self.log(f"telegram failed: {mask(str(e))}")

    def cycle(self, clock: float) -> None:
        if clock - self.alerts_loaded >= ALERTS_EVERY_S:
            self.reload(clock)
        if self.active or clock - self.beaten >= BEAT_EVERY_S:
            self.check_prices(clock)
        if clock - self.beaten >= BEAT_EVERY_S:
            self.store.beat(self.host, self.started_at, self.prices, self.price_at, self.price_error)
            self.beaten = clock


def serve(connect: Callable[[], Any], sink: Sink, stop: Callable[[], bool], host: str = "vm",
          sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
          log: Callable[[str], None] = print, fetch: Callable[[list[str]], dict[str, Decimal]] = fetch_prices) -> None:
    watcher: Watcher | None = None
    while not stop():
        try:
            if watcher is None:
                watcher = Watcher(Store(connect()), sink, host, fetch=fetch, log=log)
            watcher.cycle(clock())
        except Exception as e:  # noqa: BLE001  (database hiccup: reconnect next round; alerts are reread)
            log(f"price alerts: {type(e).__name__}: {mask(str(e))}")
            if watcher is not None:
                try:
                    watcher.store.conn.close()
                except Exception:  # noqa: BLE001, S110
                    pass
            watcher = None
            sleep(10)
        sleep(PRICE_EVERY_S)


def main() -> int:
    import os

    import psycopg

    from trading.config import load_settings

    settings = load_settings()
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not settings.database_url or not token or not chat:
        print("price alerts: DATABASE_URL, TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required", file=sys.stderr)
        return 2
    url = settings.database_url
    stopping: list[int] = []
    signal.signal(signal.SIGINT, lambda s, _f: stopping.append(s))
    signal.signal(signal.SIGTERM, lambda s, _f: stopping.append(s))

    def sleep(seconds: float) -> None:
        end = time.monotonic() + seconds
        while not stopping and time.monotonic() < end:
            time.sleep(0.2)

    print("price alert watcher started", flush=True)
    serve(lambda: psycopg.connect(url, autocommit=True, connect_timeout=10, prepare_threshold=None),
          TelegramSink(token, chat), lambda: bool(stopping), host=platform.node() or "vm", sleep=sleep,
          log=lambda m: print(m, flush=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
