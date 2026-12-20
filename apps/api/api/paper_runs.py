"""Paper books opened from a finished backtest run (docs/paper-runs-plan.md).

POST copies the run's frozen spec into a new book that starts at the next 00:00 UTC; the paper
runner (``trading.paper_runs.runner`` on the VM) steps it every hour. The browser names a run and
the starting cash; the rules always come from the stored run. Pages read only the rows they show.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from trading.backtest_runs.spec import Unsupported
from trading.paper_runs.book import open_spec, started_at

EventKind = Literal["decision", "buy", "sell", "skip", "halt"]


class CreatePaper(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID = Field(default_factory=uuid4)
    source_run_id: UUID
    name: str = Field(default="", max_length=120)
    initial_cash: float = Field(default=10_000, ge=100, le=10_000_000, allow_inf_nan=False)


class StopPaper(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="หยุดโดยผู้ใช้", min_length=1, max_length=500)


class PaperUnavailable(Exception):
    """No database, or the paper_runs migration has not been applied yet."""


class PaperNotFound(Exception):
    pass


class PaperConflict(Exception):
    pass


class PaperRefused(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


COLS = ("paper_id, name, source_run_id, profile_id, revision, status, created_at, start_at, initial_cash, last_end, "
        "last_step_at, last_error, stopped_at, stop_reason, state, summary, spec->>'cost_model_id', spec->'recipe'->>'name'")


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def item(r: tuple[Any, ...]) -> dict[str, Any]:
    return {"paper_id": str(r[0]), "name": r[1], "source_run_id": str(r[2]), "profile_id": str(r[3]), "revision": r[4],
            "status": r[5], "created_at": _iso(r[6]), "start_at": _iso(r[7]), "initial_cash": r[8], "last_end": _iso(r[9]),
            "last_step_at": _iso(r[10]), "last_error": r[11], "stopped_at": _iso(r[12]), "stop_reason": r[13],
            "state": r[14], "summary": r[15], "cost_model_id": r[16], "recipe_name": r[17]}


class PaperStore(Protocol):
    async def create(self, body: CreatePaper, author: UUID, now: datetime) -> dict[str, Any]: ...
    async def list_books(self, source_run_id: UUID | None, limit: int) -> list[dict[str, Any]]: ...
    async def get(self, paper_id: UUID) -> dict[str, Any]: ...
    async def events(self, paper_id: UUID, kind: EventKind | None, before: datetime | None, limit: int) -> list[dict[str, Any]]: ...
    async def daily(self, paper_id: UUID) -> list[dict[str, Any]]: ...
    async def stop(self, paper_id: UUID, reason: str) -> dict[str, Any]: ...
    async def compare(self, paper_id: UUID) -> list[dict[str, Any]]: ...


class NoPaper:
    async def create(self, body: CreatePaper, author: UUID, now: datetime) -> dict[str, Any]:
        raise PaperUnavailable

    async def list_books(self, source_run_id: UUID | None, limit: int) -> list[dict[str, Any]]:
        raise PaperUnavailable

    async def get(self, paper_id: UUID) -> dict[str, Any]:
        raise PaperUnavailable

    async def events(self, paper_id: UUID, kind: EventKind | None, before: datetime | None, limit: int) -> list[dict[str, Any]]:
        raise PaperUnavailable

    async def daily(self, paper_id: UUID) -> list[dict[str, Any]]:
        raise PaperUnavailable

    async def stop(self, paper_id: UUID, reason: str) -> dict[str, Any]:
        raise PaperUnavailable

    async def compare(self, paper_id: UUID) -> list[dict[str, Any]]:
        raise PaperUnavailable


class PgPaperStore:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self.pool = pool

    async def create(self, body: CreatePaper, author: UUID, now: datetime) -> dict[str, Any]:
        try:
            async with self.pool.connection() as conn, conn.transaction():
                run = await (await conn.execute(
                    "select status, spec, profile_id, revision, profile_hash from trading.backtest_runs where run_id = %s",
                    (body.source_run_id,))).fetchone()
                if run is None:
                    raise PaperNotFound
                if run[0] != "succeeded":
                    raise PaperRefused("เปิดพอร์ต Paper ได้จาก Backtest ที่รันสำเร็จแล้วเท่านั้น")
                start = started_at(now)
                try:
                    spec = open_spec(run[1], start, body.initial_cash)
                except Unsupported as e:
                    raise PaperRefused(str(e)) from e
                digest = spec.digest()
                name = body.name.strip() or f"{spec.recipe.get('name', 'Paper')} r{spec.revision}"
                previous = await (await conn.execute(
                    "select paper_id, created_by, source_run_id, initial_cash, status from trading.paper_runs where request_id = %s",
                    (body.request_id,))).fetchone()
                if previous is not None:
                    if previous[1] != author or previous[2] != body.source_run_id or previous[3] != body.initial_cash:
                        raise PaperConflict("request_id นี้ถูกใช้กับคำขออื่นแล้ว")
                    return {"paper_id": str(previous[0]), "status": previous[4], "created": False}
                paper_id = uuid4()
                await conn.execute(
                    "insert into trading.paper_runs (paper_id, request_id, created_by, name, source_run_id, profile_id, revision, "
                    "profile_hash, spec, spec_hash, engine_version, start_at, initial_cash) "
                    "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (paper_id, body.request_id, author, name, body.source_run_id, run[2], run[3], run[4],
                     Jsonb(spec.model_dump(mode="json")), digest, spec.engine_version, start.to_pydatetime(), body.initial_cash))
        except pg_errors.UniqueViolation as e:
            raise PaperConflict("request_id นี้ถูกใช้แล้ว") from e
        except pg_errors.UndefinedTable as e:
            raise PaperUnavailable from e
        return {"paper_id": str(paper_id), "status": "running", "created": True, "start_at": start.isoformat()}

    async def _rows(self, sql: str, args: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        try:
            async with self.pool.connection() as conn:
                return list(await (await conn.execute(sql, args)).fetchall())
        except pg_errors.UndefinedTable as e:
            raise PaperUnavailable from e

    async def list_books(self, source_run_id: UUID | None, limit: int) -> list[dict[str, Any]]:
        where, args = ("where source_run_id = %s", (source_run_id,)) if source_run_id else ("", ())
        rows = await self._rows(f"select {COLS} from trading.paper_runs {where} order by created_at desc limit %s", (*args, limit))
        return [item(r) for r in rows]

    async def get(self, paper_id: UUID) -> dict[str, Any]:
        rows = await self._rows(f"select {COLS}, spec, spec_hash, engine_version from trading.paper_runs where paper_id = %s",
                                (paper_id,))
        if not rows:
            raise PaperNotFound
        out = item(rows[0][:18])
        out.update(spec=rows[0][18], spec_hash=rows[0][19], engine_version=rows[0][20])
        return out

    async def events(self, paper_id: UUID, kind: EventKind | None, before: datetime | None, limit: int) -> list[dict[str, Any]]:
        where: list[str] = ["paper_id = %s"]
        args: list[Any] = [paper_id]
        if kind:
            where.append("kind = %s")
            args.append(kind)
        if before:
            where.append("at < %s")
            args.append(before)
        rows = await self._rows(f"select key, kind, at, payload, recorded_at from trading.paper_events where {' and '.join(where)} "
                                "order by at desc, key limit %s", (*args, limit))
        return [{"key": r[0], "kind": r[1], "at": _iso(r[2]), "payload": r[3], "recorded_at": _iso(r[4])} for r in rows]

    async def daily(self, paper_id: UUID) -> list[dict[str, Any]]:
        rows = await self._rows("select day, cash, qty, close, equity, bh from trading.paper_daily where paper_id = %s order by day",
                                (paper_id,))
        return [{"day": r[0].isoformat(), "cash": r[1], "qty": r[2], "close": r[3], "equity": r[4], "buy_and_hold": r[5]}
                for r in rows]

    async def stop(self, paper_id: UUID, reason: str) -> dict[str, Any]:
        rows = await self._rows("update trading.paper_runs set status = 'stopped', stopped_at = now(), stop_reason = %s "
                                "where paper_id = %s and status = 'running' returning status", (reason, paper_id))
        if not rows:
            current = await self._rows("select status from trading.paper_runs where paper_id = %s", (paper_id,))
            if not current:
                raise PaperNotFound
            return {"paper_id": str(paper_id), "status": current[0][0], "changed": False}
        return {"paper_id": str(paper_id), "status": "stopped", "changed": True}

    async def compare(self, paper_id: UUID) -> list[dict[str, Any]]:
        rows = await self._rows("select report from trading.paper_compare_days where paper_id = %s order by day", (paper_id,))
        return [r[0] for r in rows]


def now_utc() -> datetime:
    return datetime.now(UTC)
