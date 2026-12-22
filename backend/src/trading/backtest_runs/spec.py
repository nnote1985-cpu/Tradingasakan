"""Freeze a saved draft revision into a backtest run spec.

The spec holds the whole draft body, its hash, and everything else the run depends on
(dates, cash, cost model, risk policy, engine version). A run reads only its spec, so
editing the draft later never changes an old run. Recipes the engine cannot simulate
are refused with a reason instead of being approximated.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from trading.backtest_runs.dataset import DATASET_ID, FIRST_BAR, LATEST_END
from trading.strategies.library import catalog
from trading.strategies.library.bars import TIMEFRAMES

ENGINE_VERSION = "spot-bt-v1"
SUPPORTED_SCHEMA = "bot-recipe-draft-v1"


@dataclass(frozen=True)
class CostModel:
    """Fractions of price per side. Fees are charged in USDT on both sides."""
    id: str
    fee_rate: float
    slippage: float          # market orders at the bar open
    stop_slippage: float     # stop exits, also applied to a gap open below the stop


@dataclass(frozen=True)
class RiskPolicy:
    id: str
    halt_drawdown: float     # from the equity peak, checked at each 1h close
    resume: Literal["never", "fresh_signal"]
    cooldown_days: int = 0   # fresh_signal: earliest decision after the HALT sale that may trade again


COST_MODELS = {c.id: c for c in [
    CostModel("spot-base-v1", fee_rate=0.001, slippage=0.0002, stop_slippage=0.0005),
    CostModel("spot-2x-v1", fee_rate=0.002, slippage=0.0004, stop_slippage=0.001),
]}
RISK_POLICIES = {r.id: r for r in [
    RiskPolicy("halt25-v1", halt_drawdown=0.25, resume="never"),
    # After the HALT sale: stay in cash for cooldown_days, then trade again only on a fresh entry
    # (the entry weight must rise again, so a signal that stayed on does not buy back at once).
    # The drawdown peak restarts from equity at the resume, so a later HALT is measured from there.
    RiskPolicy("halt25-resume7-v1", halt_drawdown=0.25, resume="fresh_signal", cooldown_days=7),
]}

# Bars of history a strategy needs before its weight stops depending on where the history starts
# (measured in tests/unit/test_strategy_library_lookahead.py). Scaled up when a param is larger
# than its default.
WARMUP_BARS = {1: 160, 2: 140, 3: 180, 4: 180, 5: 800, 6: 30, 7: 140, 8: 40, 9: 260, 10: 120,
               11: 110, 12: 20, 13: 40}


class Unsupported(ValueError):
    """The draft or request cannot be backtested; the message is shown to the user."""


class RunRequest(BaseModel):
    """What the browser may choose. Everything else comes from the stored draft revision."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    start_utc: datetime
    end_utc: datetime
    initial_cash: float = Field(default=10_000, ge=100, le=10_000_000, allow_inf_nan=False)
    cost_model_id: str = "spot-base-v1"
    risk_policy_id: str = "halt25-v1"
    dataset_id: str = DATASET_ID


def body_hash(body: dict[str, Any]) -> str:
    """Same encoding as the drafts API (apps/api/api/profile_drafts.normalized)."""
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _rule_warmup(rule: dict[str, Any]) -> pd.Timedelta:
    spec = catalog.get(rule["number"])
    ratio = 1.0
    for k, p in spec.params.items():
        v = rule["params"].get(k, p.default)
        if isinstance(p.default, int) and p.default > 0 and v > p.default:
            ratio = max(ratio, v / p.default)
    return TIMEFRAMES[rule["timeframe"]] * int(WARMUP_BARS[rule["number"]] * ratio + 1)


def _check_rule(rule: dict[str, Any], what: str) -> None:
    spec = catalog.get(rule["number"])
    if rule.get("version") != spec.version:
        raise Unsupported(f"{what}: กลยุทธ์ #{rule['number']} ตอนนี้เป็น version {spec.version} แต่ร่างตรึงไว้ที่ {rule.get('version')}")
    if rule["timeframe"] not in spec.timeframes:
        raise Unsupported(f"{what}: กลยุทธ์ #{rule['number']} ใช้กับ timeframe {rule['timeframe']} ไม่ได้")
    try:
        resolved = spec.resolve(rule["params"])
    except ValueError as e:
        raise Unsupported(f"{what}: {e}") from e
    if resolved != rule["params"]:
        raise Unsupported(f"{what}: ค่าพารามิเตอร์ใน revision นี้ไม่ได้ตรึงครบ (params not pinned)")


def rules_of(body: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    if body["setup_mode"] == "preset":
        p = body["preset_profile"]
        return [(f"preset #{s['number']}", {"number": s["number"], "version": body["preset_strategy_versions"].get(str(s["number"])),
                                            "timeframe": s["timeframe"], "params": s["params"]}) for s in p["strategies"]]
    out = [("Entry", body["entry"])]
    if body.get("trend_filter"):
        out.append(("ตัวกรองเทรนด์", body["trend_filter"]))
    if body.get("exit_rule"):
        out.append(("กฎออก", body["exit_rule"]))
    return out


def warmup(body: dict[str, Any]) -> pd.Timedelta:
    w = max(_rule_warmup(r) for _, r in rules_of(body))
    stop = body["stop_loss"]
    if stop["kind"] != "fixed_percent":
        w = max(w, TIMEFRAMES[body["timeframe"]] * (3 * int(stop["atr_period"]) + 1))
    return w.ceil("1D") + pd.Timedelta(days=1)


class RunSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    engine_version: str = ENGINE_VERSION
    profile_id: str
    revision: int
    profile_hash: str
    recipe: dict[str, Any]
    dataset_id: str
    start_utc: datetime
    end_utc: datetime
    load_start_utc: datetime
    initial_cash: float
    cost_model_id: str
    risk_policy_id: str

    def canonical(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    def digest(self) -> str:
        return hashlib.sha256(self.canonical().encode()).hexdigest()


def _utc(t: datetime, name: str) -> pd.Timestamp:
    ts = pd.Timestamp(t)
    if ts.tzinfo is None:
        raise Unsupported(f"{name} ต้องระบุเขตเวลา")
    ts = ts.tz_convert("UTC")
    if ts != ts.floor("1D"):
        raise Unsupported(f"{name} ต้องเป็นเวลา 00:00 UTC")
    return ts


def build_spec(profile_id: str, revision: int, body: dict[str, Any], stored_hash: str, req: RunRequest) -> RunSpec:
    if body_hash(body) != stored_hash:
        raise Unsupported("เนื้อหา revision ที่บันทึกไว้ไม่ตรงกับ hash")
    if body.get("schema_version") != SUPPORTED_SCHEMA:
        raise Unsupported(f"ยังไม่รองรับร่างรูปแบบ {body.get('schema_version')!r}")
    if body.get("instrument") != "BTCUSDT_SPOT":
        raise Unsupported("ตอนนี้ Backtest ได้เฉพาะ BTCUSDT Spot")
    if body["setup_mode"] == "preset" and body["preset_profile"].get("decision_clock") != "1d":
        raise Unsupported("Preset ประเมินรายวันเท่านั้น")
    for what, rule in rules_of(body):
        _check_rule(rule, what)
    if req.dataset_id != DATASET_ID:
        raise Unsupported(f"ไม่รู้จักชุดข้อมูล {req.dataset_id!r}")
    if req.cost_model_id not in COST_MODELS:
        raise Unsupported(f"ไม่รู้จักแบบต้นทุน {req.cost_model_id!r}")
    if req.risk_policy_id not in RISK_POLICIES:
        raise Unsupported(f"ไม่รู้จักนโยบายความเสี่ยง {req.risk_policy_id!r}")
    start, end = _utc(req.start_utc, "วันเริ่ม"), _utc(req.end_utc, "วันสิ้นสุด")
    if end <= start + pd.Timedelta(days=30):
        raise Unsupported("ช่วงทดสอบต้องยาวกว่า 30 วัน")
    if end > LATEST_END:
        raise Unsupported("วันสิ้นสุดต้องไม่เกิน 2026-01-01 เพราะปี 2026 เป็นช่วงยืนยันผล C2 ที่กันไว้")
    load_start = start - warmup(body)
    if load_start < FIRST_BAR.floor("1D"):
        earliest = (FIRST_BAR.floor("1D") + warmup(body)).strftime("%Y-%m-%d")
        raise Unsupported(f"กลยุทธ์นี้ต้องใช้ข้อมูลย้อนหลังก่อนวันเริ่มเพื่อคำนวณอินดิเคเตอร์ วันเริ่มที่เร็วที่สุดคือ {earliest}")
    return RunSpec(profile_id=profile_id, revision=revision, profile_hash=stored_hash, recipe=body, dataset_id=req.dataset_id,
                   start_utc=start.to_pydatetime(), end_utc=end.to_pydatetime(), load_start_utc=load_start.to_pydatetime(),
                   initial_cash=req.initial_cash, cost_model_id=req.cost_model_id, risk_policy_id=req.risk_policy_id)
