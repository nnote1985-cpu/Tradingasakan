"""System-test bot (docs/systest-bot-plan.md): a configured bot on the tn-systest-sma-v1 template, decided per 15-minute
bar by PeriodBot, through the same executor, gateway and stores as BOT1, on a throwaway PostgreSQL and an in-memory Binance."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pandas as pd
import pytest

from tests.integration.test_configured_bot_m4 import BotRig
from tests.integration.test_migrations import db  # noqa: F401  (module-scoped local PostgreSQL fixture)
from tests.integration.test_r10a_p5 import SyncPool
from trading.bots import config, loader
from trading.contracts.strategy import Market, StrategyInputs, TargetDecision
from trading.execution.period_store import PeriodDecisions
from trading.execution.safety import SafetyState
from trading.runtime.configured_bot import ConfiguredBot
from trading.runtime.executor import Executor
from trading.runtime.guardian import GuardedBook, Guardian
from trading.runtime.period_bot import PeriodBot, last_closed
from trading.strategies.systest_sma import PERIOD, SysTestSma

pytest.importorskip("psycopg")
SYSTEST = {"template": "tn-systest-sma-v1", "version": "tn-systest-sma-v1", "timeframe": "15m", "params": {}}


def systest_body(account, **over):
    return {"name": "systest", "account": account, "venue": "SPOT_TESTNET", "instrument": {"symbol": "BTCUSDT", "market": "SPOT"},
            "strategy": SYSTEST, "allocation": {"asset": "USDT", "amount": "200"}, "mode": "TESTNET", **over}


# --- config and strategy (no database) -------------------------------------------------------

def test_template_validates_and_fills_defaults():
    c = config.parse(systest_body("SYS"))
    body, _h = config.normalize(c)
    assert body["strategy"]["params"] == {"fast": 5, "slow": 20}
    with pytest.raises(config.ConfigInvalid) as e:
        config.parse(systest_body("SYS", strategy={**SYSTEST, "timeframe": "1d"}, allocation={"asset": "USDT", "amount": "1000"}))
    assert {x.code for x in e.value.errors} == {"timeframe_unsupported", "allocation_bounds"}


def bars(closes, end: datetime) -> pd.DataFrame:
    idx = pd.DatetimeIndex([pd.Timestamp(end) - PERIOD * i for i in range(len(closes) - 1, -1, -1)])
    return pd.DataFrame({"close": [float(x) for x in closes]}, index=idx)


def test_strategy_crosses_and_waits():
    s, t = SysTestSma(3, 6), datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
    now = t + PERIOD
    up = s.decide(StrategyInputs(bars=bars([1, 1, 1, 1, 2, 3], t)), t, now)
    down = s.decide(StrategyInputs(bars=bars([3, 3, 3, 3, 2, 1], t)), t, now)
    assert up is not None and up.target_weight == 1 and down is not None and down.target_weight == 0
    assert s.decide(StrategyInputs(bars=bars([1] * 6, t - PERIOD)), t, now) is None          # bar not out yet
    short = s.decide(StrategyInputs(bars=bars([1, 2], t)), t, now)
    assert short is not None and short.target_weight is None                                  # too little history
    with pytest.raises(ValueError):
        SysTestSma(5, 5)


def test_last_closed_bar():
    p = timedelta(minutes=15)
    assert last_closed(datetime(2027, 1, 1, 12, 15, 6, tzinfo=UTC), p) == datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
    assert last_closed(datetime(2027, 1, 1, 12, 15, 2, tzinfo=UTC), p) == datetime(2027, 1, 1, 11, 45, tzinfo=UTC)   # grace


# --- running (database + fake exchange) -----------------------------------------------------------

class SysRig(BotRig):
    def __init__(self, db) -> None:  # noqa: F811
        import tests.integration.test_configured_bot_m4 as m4

        self._orig, m4.body = m4.body, systest_body          # BotRig approves a bot built from m4.body
        try:
            super().__init__(db, mode="TESTNET")
        finally:
            m4.body = self._orig
        self.bar_weights: dict[datetime, D | None] = {}

    def fetch(self, day):  # type: ignore[override]
        if day not in self.bar_weights:
            return None
        w = self.bar_weights[day]
        return TargetDecision.make(strategy_version="tn-systest-sma-v1", instrument="BTCUSDT", market=Market.SPOT, day=day,
                                   target_weight=w, reason=f"test {w}", inputs={"w": None if w is None else str(w)}, data_ready_at=self.t)

    def make(self, conformance: bool = False) -> Executor:
        ex = Executor(self.store, self.adapter, self.alerts, persist=self.persist, conformance=None,  # type: ignore[arg-type]
                      quote=self.quote, verdict=self.check, now=lambda: self.t, mono=lambda: self.mono_s, log=lambda _m: None)
        rev = loader.load_for_account(self.store.conn, self.account)
        self.bot = ConfiguredBot.build(self.store, rev, fetch=self.fetch, pool=SyncPool())
        ex.r10a = self.bot  # type: ignore[assignment]
        ex.guardian = Guardian(self.store, [GuardedBook(self.bot.book, self.bot.allocation)])
        return ex

    @property
    def bar(self) -> datetime:
        return last_closed(self.t, PERIOD)

    def row(self, bar: datetime) -> dict:
        r = PeriodDecisions(self.store).load_decision(self.bot.book, bar)
        assert r is not None
        return r

    def row_or_none(self, bar: datetime) -> dict | None:
        return PeriodDecisions(self.store).load_decision(self.bot.book, bar)

    def next_bar(self) -> None:
        self.advance(PERIOD.total_seconds())


def sys_started(db) -> SysRig:  # noqa: F811
    r = SysRig(db)
    r.executor.start(r.token)
    r.tick()
    assert r.executor.safety.state is SafetyState.RUNNING
    r.advance(600)
    return r


def test_configured_systest_bot_is_a_period_bot(db):  # noqa: F811
    r = sys_started(db)
    assert isinstance(r.bot.inner, PeriodBot) and r.bot.inner.period == PERIOD


def test_trades_every_flip_and_records_planned_price(db):  # noqa: F811
    r = sys_started(db)
    seen = []
    for w in ("1", "1", "0", "1", "0"):
        bar = r.bar
        r.bar_weights[bar] = D(w)
        r.tick(6)
        seen.append(r.row(bar)["action"])
        assert (r.held() > 0) == (w == "1")
        r.next_bar()
    assert seen == ["OPEN", "HOLD", "REBALANCE", "REBALANCE", "REBALANCE"]
    assert r.orders() == 4                                      # one order per flip, none on HOLD
    rows = r.store.conn.execute("select planned_price, quote_bid, quote_ask, client_order_id from trading.exec_period_decisions "
                                "where account = %s and action <> 'HOLD'", (r.account,)).fetchall()
    assert len(rows) == 4 and all(p and b and a and cid for p, b, a, cid in rows)
    assert r.store.conn.execute("select count(*) from trading.exec_strategy_decisions where account = %s",
                                (r.account,)).fetchone()[0] == 0          # the daily table is not touched
    assert not [k for s, k, _t in r.alerts.items if s.value == "INFO" and ("-decision" in k or "-trade" in k)]   # log only


def test_restart_sends_no_duplicate(db):  # noqa: F811
    r = sys_started(db)
    bar = r.bar
    r.bar_weights[bar] = D("1")
    r.tick(6)
    assert r.orders() == 1
    r.executor = r.make()                                       # a restart: new executor and bot, same database
    r.executor.start(r.token)
    r.tick(6)
    assert r.orders() == 1 and r.row(bar)["executed_at"] is not None


def test_missed_bars_are_superseded(db):  # noqa: F811
    r = sys_started(db)
    first = r.bar
    r.bar_weights[first] = D("1")
    quote, r.executor.quote = r.executor.quote, lambda: None      # no price: this bar's order cannot be planned
    r.tick(4, every=10)
    assert r.row(first)["executed_at"] is None and r.orders() == 0
    r.executor.quote = quote
    r.next_bar()
    r.bar_weights[r.bar] = D("0")
    r.tick(4, every=10)
    assert r.row(first)["outcome"].startswith("superseded by")


def test_report_counts_fills_and_slippage(db):  # noqa: F811
    from scripts.systest_report import report

    r = sys_started(db)
    since = r.t - timedelta(hours=1)
    for w in ("1", "0"):
        r.bar_weights[r.bar] = D(w)
        r.tick(6)
        r.next_bar()
    out = report(db, r.account, since)
    assert out["orders"] == 2 and out["filled"] == 2 and out["buys"] == 1 and out["stuck_orders"] == [] and out["not_filled"] == []
    assert out["slippage_bps"]["n"] == 2 and out["actions"]["OPEN"] == 1
    assert D(out["book_btc_from_fills"][r.bot.book]) == 0


def test_an_order_in_flight_is_finished_before_the_next_bar(db):  # noqa: F811
    r = sys_started(db)
    first = r.bar
    r.bar_weights[first] = D("1")
    for _ in range(6):                                         # until the order is queued, and not a tick more
        r.tick(1, every=10)
        if r.row_or_none(first) and r.row(first)["client_order_id"]:
            break
    assert r.row(first)["client_order_id"] is not None and r.row(first)["executed_at"] is None
    r.next_bar()
    r.bar_weights[r.bar] = D("1")
    r.tick(6)
    out = r.row(first)["outcome"]
    assert out is not None and "superseded" not in out and r.row(r.bar)["action"] == "HOLD"
