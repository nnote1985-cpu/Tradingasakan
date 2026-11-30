"""A strategy that decides on every closed bar, on one Spot Testnet book (docs/systest-bot-plan.md).

``PeriodBot`` is :class:`~trading.runtime.target_bot.TargetBot` with three things changed, and nothing on
the order side: the same planner, the same ``accept_intent``, the same gateway, executor, Guardian and
reconcile as BOT1. What changes:

- the close to decide on is the last closed bar (``strategy.period``, e.g. 15 minutes), not yesterday;
- decisions live in ``trading.exec_period_decisions`` (keyed by the bar's open time), with the Testnet
  quote the order was planned at, so slippage can be measured;
- it asks for data every 20 seconds until the bar is out, and routine messages (decision made, trade
  done) go to the log only: at 96 bars a day they would drown Telegram. Warnings and failures (inputs
  failed, order refused, 5 attempts without a fill, Guardian, reconcile) stay alerts.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from trading.execution.period_store import PeriodDecisions
from trading.runtime.target_bot import TargetBot

if TYPE_CHECKING:
    from trading.runtime.executor import Executor

RETRY_EVERY_S = 20.0
GRACE = timedelta(seconds=5)                 # Binance needs a moment after the bar closes to serve it


def last_closed(now: datetime, period: timedelta) -> datetime:
    """Open time of the newest bar of length ``period`` that closed at least GRACE before ``now``."""
    t = now.astimezone(UTC) - GRACE
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    current = epoch + ((t - epoch) // period) * period
    return current - period


@dataclass
class PeriodBot(TargetBot):
    retry_every_s: float = RETRY_EVERY_S

    def __post_init__(self) -> None:
        if self.decisions is None:
            self.decisions = PeriodDecisions(self.store)
        super().__post_init__()
        self.period: timedelta = self.strategy.period  # type: ignore[attr-defined]

    def due(self, now: datetime) -> tuple[datetime, bool]:
        return last_closed(now, self.period), True

    def step(self, ex: Executor, token: int) -> None:
        """Finish a bar whose order is still out before deciding the next one.

        Otherwise the next bar's decision marks it "superseded" although its order filled (seen on SYS
        2026-11-30: the 02:15 bar bought, then the 02:30 decision came 13 s later and overwrote its outcome).
        """
        prev = self.decisions.in_flight(self.book)
        if prev is not None and prev["day"] < self.due(ex.now())[0]:
            self._execute(ex, token, prev)
            if self.decisions.load_decision(self.book, prev["day"])["executed_at"] is None:
                self.last = prev
                return
        super().step(ex, token)

    def info(self, ex: Executor, key: str, text: str) -> None:
        ex.log(f"{key}: {text}")

    def sent(self, token: int, now: datetime, day: Any, planned_price: Decimal, quote: Any) -> None:
        self.decisions.planned(token, now, self.book, day, planned_price, quote.bid, quote.ask)

    def body(self) -> dict[str, Any]:
        r = self.last
        out = super().body()
        if r is not None and out["decision"] is not None:
            out["decision"]["period_start"] = r["day"].isoformat()
        return out
