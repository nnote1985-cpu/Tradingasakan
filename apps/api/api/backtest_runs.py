"""Backtest runs of saved draft revisions (docs/backtest-runs-plan.md).

POST freezes the stored revision into a run spec and queues it; the research worker
(``trading.backtest_runs.worker``) runs it. The browser names a draft revision and a period;
the recipe itself always comes from the database. Finished results are immutable, so they are
kept decompressed in a small in-process cache to spare database egress.
"""
from __future__ import annotations

import gzip
import json
from collections import OrderedDict
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from trading.backtest_runs.dataset import DATASET_ID
from trading.backtest_runs.spec import COST_MODELS, ENGINE_VERSION, RISK_POLICIES, RunRequest, Unsupported, build_spec


class CreateRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID = Field(default_factory=uuid4)
    profile_id: UUID
    revision: int = Field(ge=1)
    profile_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    start_utc: datetime
    end_utc: datetime
    initial_cash: float = Field(default=10_000, ge=100, le=10_000_000, allow_inf_nan=False)
    cost_model_id: str = "spot-base-v1"
    risk_policy_id: str = "halt25-v1"
    dataset_id: str = DATASET_ID


class RunsUnavailable(Exception):
    """No database, or the backtest_runs migration has not been applied yet."""


class RunConflict(Exception):
    pass


class RunNotFound(Exception):
    pass


class RunRefused(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def options() -> dict[str, Any]:
    """Choices the run form offers."""
    from trading.backtest_runs.dataset import FIRST_BAR, LATEST_END
    return {"dataset_id": DATASET_ID, "data_from": FIRST_BAR.date().isoformat(), "latest_end": LATEST_END.date().isoformat(),
            "cost_models": [{"id": c.id, "fee_rate": c.fee_rate, "slippage": c.slippage, "stop_slippage": c.stop_slippage}
                            for c in COST_MODELS.values()],
            "risk_policies": [{"id": r.id, "halt_drawdown": r.halt_drawdown, "resume": r.resume, "cooldown_days": r.cooldown_days}
                              for r in RISK_POLICIES.values()],
            "engine_version": ENGINE_VERSION}


LIST_COLS = ("run_id, profile_id, revision, status, created_at, started_at, finished_at, attempts, error, summary, "
             "spec->'recipe'->>'name', spec->>'start_utc', spec->>'end_utc', spec->>'initial_cash', spec->>'cost_model_id'")


def list_item(r: tuple[Any, ...]) -> dict[str, Any]:
    return {"run_id": str(r[0]), "profile_id": str(r[1]), "revision": r[2], "status": r[3], "created_at": r[4].isoformat(),
            "started_at": r[5].isoformat() if r[5] else None, "finished_at": r[6].isoformat() if r[6] else None,
            "attempts": r[7], "error": r[8], "summary": r[9], "name": r[10], "start_utc": r[11], "end_utc": r[12],
            "initial_cash": float(r[13]), "cost_model_id": r[14]}


class RunStore(Protocol):
    async def create(self, body: CreateRun, author: UUID) -> dict[str, Any]: ...
    async def list(self, profile_id: UUID | None, status: str | None, limit: int) -> list[dict[str, Any]]: ...
    async def get(self, run_id: UUID) -> dict[str, Any]: ...
    async def result(self, run_id: UUID) -> dict[str, Any]: ...


class NoRuns:
    async def create(self, body: CreateRun, author: UUID) -> dict[str, Any]:
        raise RunsUnavailable

    async def list(self, profile_id: UUID | None, status: str | None, limit: int) -> list[dict[str, Any]]:
        raise RunsUnavailable

    async def get(self, run_id: UUID) -> dict[str, Any]:
        raise RunsUnavailable

    async def result(self, run_id: UUID) -> dict[str, Any]:
        raise RunsUnavailable


class PgRunStore:
    def __init__(self, pool: AsyncConnectionPool, cache_size: int = 16) -> None:
        self.pool = pool
        self.cache: OrderedDict[UUID, dict[str, Any]] = OrderedDict()
        self.cache_size = cache_size

    async def create(self, body: CreateRun, author: UUID) -> dict[str, Any]:
        try:
            async with self.pool.connection() as conn, conn.transaction():
                draft = await (await conn.execute(
                    "select body, digest from trading.bot_profile_drafts where profile_id = %s and revision = %s",
                    (body.profile_id, body.revision))).fetchone()
                if draft is None:
                    raise RunNotFound
                if draft[1] != body.profile_hash:
                    raise RunConflict("ร่าง revision นี้มี hash ไม่ตรงกับที่หน้าเว็บส่งมา กรุณาโหลดใหม่")
                req = RunRequest(start_utc=body.start_utc, end_utc=body.end_utc, initial_cash=body.initial_cash,
                                 cost_model_id=body.cost_model_id, risk_policy_id=body.risk_policy_id, dataset_id=body.dataset_id)
                try:
                    spec = build_spec(str(body.profile_id), body.revision, draft[0], draft[1], req)
                except Unsupported as e:
                    raise RunRefused(str(e)) from e
                digest = spec.digest()
                previous = await (await conn.execute(
                    "select run_id, created_by, spec_hash, status from trading.backtest_runs where request_id = %s",
                    (body.request_id,))).fetchone()
                if previous is not None:
                    if previous[1] != author or previous[2] != digest:
                        raise RunConflict("request_id นี้ถูกใช้กับคำขออื่นแล้ว")
                    return {"run_id": str(previous[0]), "status": previous[3], "created": False}
                run_id = uuid4()
                await conn.execute(
                    "insert into trading.backtest_runs (run_id, request_id, created_by, profile_id, revision, profile_hash, spec, "
                    "spec_hash, engine_version) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (run_id, body.request_id, author, body.profile_id, body.revision, body.profile_hash,
                     Jsonb(spec.model_dump(mode="json")), digest, spec.engine_version))
        except pg_errors.UniqueViolation as e:            # the same request_id raced in
            raise RunConflict("request_id นี้ถูกใช้แล้ว") from e
        except pg_errors.UndefinedTable as e:
            raise RunsUnavailable from e
        return {"run_id": str(run_id), "status": "queued", "created": True}

    async def list(self, profile_id: UUID | None, status: str | None, limit: int) -> list[dict[str, Any]]:
        where: list[str] = []
        args: list[Any] = []
        if profile_id is not None:
            where.append("profile_id = %s")
            args.append(profile_id)
        if status is not None:
            where.append("status = %s")
            args.append(status)
        sql = (f"select {LIST_COLS} from trading.backtest_runs {'where ' + ' and '.join(where) if where else ''} "
               f"order by created_at desc limit %s")
        try:
            async with self.pool.connection() as conn:
                rows = await (await conn.execute(sql, (*args, limit))).fetchall()
        except pg_errors.UndefinedTable as e:
            raise RunsUnavailable from e
        return [list_item(r) for r in rows]

    async def get(self, run_id: UUID) -> dict[str, Any]:
        try:
            async with self.pool.connection() as conn:
                row = await (await conn.execute(
                    f"select {LIST_COLS}, spec, spec_hash, engine_version, git_commit, dataset_hash, result_checksum, created_by "
                    "from trading.backtest_runs where run_id = %s", (run_id,))).fetchone()
        except pg_errors.UndefinedTable as e:
            raise RunsUnavailable from e
        if row is None:
            raise RunNotFound
        item = list_item(row[:15])
        item.update(spec=row[15], spec_hash=row[16], engine_version=row[17], git_commit=row[18], dataset_hash=row[19],
                    result_checksum=row[20], created_by=str(row[21]))
        return item

    async def result(self, run_id: UUID) -> dict[str, Any]:
        if run_id in self.cache:
            self.cache.move_to_end(run_id)
            return self.cache[run_id]
        try:
            async with self.pool.connection() as conn:
                row = await (await conn.execute("select status, result_gz from trading.backtest_runs where run_id = %s",
                                                (run_id,))).fetchone()
        except pg_errors.UndefinedTable as e:
            raise RunsUnavailable from e
        if row is None or row[0] != "succeeded":
            raise RunNotFound
        result: dict[str, Any] = json.loads(gzip.decompress(bytes(row[1])))
        self.cache[run_id] = result
        if len(self.cache) > self.cache_size:
            self.cache.popitem(last=False)
        return result


def detail(item: dict[str, Any], result: dict[str, Any] | None) -> dict[str, Any]:
    if result is not None:
        item = {**item, "events": result["events"], "limits": result["limits"], "data": result["data"],
                "skipped_count": len(result["skipped"]), "trade_count": len(result["trades"])}
    return item


def trades_page(result: dict[str, Any], offset: int, limit: int) -> dict[str, Any]:
    trades = result["trades"]
    return {"total": len(trades), "offset": offset, "items": trades[offset:offset + limit], "skipped": result["skipped"]}


def equity_view(result: dict[str, Any]) -> dict[str, Any]:
    points, peak_s, peak_b = [], 0.0, 0.0
    for day, eq, bh in result["equity"]:
        peak_s, peak_b = max(peak_s, eq), max(peak_b, bh)
        points.append({"day": day, "strategy": eq, "buy_and_hold": bh,
                       "strategy_drawdown": round(1 - eq / peak_s, 6) if peak_s else 0.0,
                       "buy_and_hold_drawdown": round(1 - bh / peak_b, 6) if peak_b else 0.0})
    return {"points": points}
