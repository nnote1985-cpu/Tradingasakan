"""Price alerts (docs/price-alerts-plan.md): set, list and cancel targets from the web.

The API only writes rows in trading.price_alerts; the tradingasakan-alerts watcher on the VM reads them,
watches the price and sends Telegram. Before the migration is applied the tables do not exist and the
list answers ``"available": false``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol

from psycopg import errors as pg_errors
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict, Field

MAX_ACTIVE = 50
RECENT = 30
WATCHER_STALE = timedelta(minutes=3)      # the watcher writes its heartbeat about once a minute

KEYS = ("id", "symbol", "direction", "target", "note", "created_by", "created_at", "status", "triggered_at",
        "trigger_price", "notified_at", "notify_error", "cancelled_at")
LIST_SQL = f"""
(select {", ".join(KEYS)} from trading.price_alerts where status = 'active' order by id desc)
union all
(select {", ".join(KEYS)} from trading.price_alerts where status <> 'active' order by id desc limit {RECENT})
"""
WATCHER_SQL = "select host, started_at, seen_at, prices, price_at, last_error from trading.price_alert_watcher where id = 1"


class AlertsUnavailable(Exception):
    """The price alert tables have not been created yet."""


class AlertRefused(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class NewAlert(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    symbol: Literal["BTCUSDT", "ETHUSDT"]
    direction: Literal["above", "below"]
    target: Decimal = Field(gt=0, max_digits=38, decimal_places=8)
    note: str = Field(default="", max_length=200)


class AlertStore(Protocol):
    async def rows(self) -> tuple[list[dict[str, Any]], dict[str, Any] | None]: ...
    async def add(self, a: NewAlert, actor: str) -> int | None: ...
    async def cancel(self, alert_id: int) -> bool: ...


class NoAlerts:
    async def rows(self) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        raise AlertsUnavailable

    async def add(self, a: NewAlert, actor: str) -> int | None:
        raise AlertsUnavailable

    async def cancel(self, alert_id: int) -> bool:
        raise AlertsUnavailable


class PgAlertStore:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self.pool = pool

    async def rows(self) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        try:
            async with self.pool.connection() as conn:
                rows = await (await conn.execute(LIST_SQL)).fetchall()
                w = await (await conn.execute(WATCHER_SQL)).fetchone()
        except pg_errors.UndefinedTable as e:
            raise AlertsUnavailable from e
        watcher = dict(zip(("host", "started_at", "seen_at", "prices", "price_at", "last_error"), w, strict=True)) if w else None
        return [dict(zip(KEYS, r, strict=True)) for r in rows], watcher

    async def add(self, a: NewAlert, actor: str) -> int | None:
        """Insert unless MAX_ACTIVE alerts are already active (checked in the same statement)."""
        try:
            async with self.pool.connection() as conn:
                row = await (await conn.execute(
                    "insert into trading.price_alerts (symbol, direction, target, note, created_by) "
                    "select %s, %s, %s, %s, %s where (select count(*) from trading.price_alerts where status = 'active') < %s "
                    "returning id", (a.symbol, a.direction, a.target, a.note, actor, MAX_ACTIVE))).fetchone()
        except pg_errors.UndefinedTable as e:
            raise AlertsUnavailable from e
        return int(row[0]) if row else None

    async def cancel(self, alert_id: int) -> bool:
        try:
            async with self.pool.connection() as conn:
                row = await (await conn.execute(
                    "update trading.price_alerts set status = 'cancelled', cancelled_at = now() "
                    "where id = %s and status = 'active' returning id", (alert_id,))).fetchone()
        except pg_errors.UndefinedTable as e:
            raise AlertsUnavailable from e
        return row is not None


def _txt(v: Any) -> Any:
    if isinstance(v, Decimal):
        return format(v.normalize(), "f")
    if isinstance(v, datetime):
        return v.astimezone(UTC).isoformat()
    return v


def view(rows: list[dict[str, Any]], watcher: dict[str, Any] | None, now: datetime, can_edit: bool) -> dict[str, Any]:
    w = None
    if watcher:
        w = {k: _txt(v) for k, v in watcher.items()}
        w["stale"] = now - watcher["seen_at"] > WATCHER_STALE
    return {"available": True, "can_edit": can_edit, "max_active": MAX_ACTIVE, "watcher": w,
            "alerts": [{k: _txt(v) for k, v in r.items()} for r in rows]}


async def list_view(store: AlertStore, can_edit: bool, now: datetime | None = None) -> dict[str, Any]:
    try:
        rows, watcher = await store.rows()
    except AlertsUnavailable:
        return {"available": False, "can_edit": can_edit, "max_active": MAX_ACTIVE, "watcher": None, "alerts": []}
    return view(rows, watcher, now or datetime.now(UTC), can_edit)


async def create(store: AlertStore, a: NewAlert, actor: str) -> dict[str, Any]:
    try:
        rid = await store.add(a, actor)
    except AlertsUnavailable:
        raise AlertRefused(503, "alerts_unavailable", "ยังไม่มีตารางแจ้งเตือนราคาในฐานข้อมูล") from None
    if rid is None:
        raise AlertRefused(409, "too_many_alerts", f"ตั้งแจ้งเตือนที่ยังรออยู่ได้ไม่เกิน {MAX_ACTIVE} รายการ ลบอันที่ไม่ใช้ก่อน")
    return {"id": rid}


async def cancel(store: AlertStore, alert_id: int) -> dict[str, Any]:
    try:
        ok = await store.cancel(alert_id)
    except AlertsUnavailable:
        raise AlertRefused(503, "alerts_unavailable", "ยังไม่มีตารางแจ้งเตือนราคาในฐานข้อมูล") from None
    if not ok:
        raise AlertRefused(409, "not_active", "แจ้งเตือนนี้ไม่ได้รออยู่แล้ว (แจ้งไปแล้วหรือถูกลบแล้ว)")
    return {"id": alert_id, "status": "cancelled"}
