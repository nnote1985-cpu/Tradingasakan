"""Decisions of bots that decide on every closed bar (``trading.exec_period_decisions``, docs/systest-bot-plan.md).

The same five calls as the daily ones on :class:`~trading.execution.store.ExecStore` (``load_decision``,
``last_weight``, ``add_decision``, ``decision_attempt``, ``finish_decision``), keyed by the bar's open time
instead of a date, so :class:`~trading.runtime.target_bot.TargetBot` runs unchanged on either table. Every
write checks the writer lease like the daily ones. Plus :meth:`planned`: the Testnet quote an order was
planned at, which the report compares with the fill (slippage).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from trading.execution.store import ExecStore

TABLE = "trading.exec_period_decisions"
KEYS = ("day", "weight", "previous_weight", "action", "notes", "attempts", "client_order_id", "executed_at", "outcome", "decided_at")


class PeriodDecisions:
    def __init__(self, store: ExecStore) -> None:
        self.store = store

    @property
    def conn(self) -> Any:
        return self.store.conn

    @property
    def account(self) -> str:
        return self.store.account

    def load_decision(self, book: str, start: datetime) -> dict[str, Any] | None:
        row = self.store._remember(("period_decision", book, start), lambda: self._decision_row(book, start))
        return None if row is None else dict(zip(KEYS, row, strict=True))

    def _decision_row(self, book: str, start: datetime) -> Any:
        return self.conn.execute(
            "select period_start, weight, previous_weight, action, notes, attempts, client_order_id, executed_at, outcome, decided_at "
            f"from {TABLE} where account = %s and book = %s and period_start = %s", (self.account, book, start)).fetchone()

    def in_flight(self, book: str) -> dict[str, Any] | None:
        """The newest decision that has sent an order and is not finished yet, if any."""
        row = self.conn.execute(
            "select period_start, weight, previous_weight, action, notes, attempts, client_order_id, executed_at, outcome, decided_at "
            f"from {TABLE} where account = %s and book = %s and executed_at is null and client_order_id is not null "
            "order by period_start desc limit 1", (self.account, book)).fetchone()
        return None if row is None else dict(zip(KEYS, row, strict=True))

    def last_weight(self, book: str, before: datetime) -> Decimal | None:
        row = self.conn.execute(f"select weight from {TABLE} where account = %s and book = %s and period_start < %s "
                                "and weight is not null order by period_start desc limit 1", (self.account, book, before)).fetchone()
        return None if row is None else Decimal(row[0])

    def add_decision(self, token: int, now: datetime, *, book: str, rules_version: str, day: datetime, weight: Decimal | None,
                     previous_weight: Decimal | None, action: str, notes: str, inputs: dict[str, Any], inputs_sha256: str,
                     data_ready_at: datetime) -> bool:
        """Record ``book``'s decision for the bar opened at ``day`` once; older unexecuted ones end as superseded."""
        with self.conn.transaction():
            self.store._check_token(token, now)
            row = self.conn.execute(
                f"insert into {TABLE} (account, book, rules_version, period_start, weight, previous_weight, action, notes, "
                "inputs, inputs_sha256, data_ready_at, decided_at) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "on conflict do nothing returning period_start",
                (self.account, book, rules_version, day, weight, previous_weight, action, notes, Jsonb(inputs), inputs_sha256,
                 data_ready_at, now)).fetchone()
            if row is None:
                return False
            self.conn.execute(f"update {TABLE} set executed_at = %s, outcome = 'superseded by ' || %s "
                              "where account = %s and book = %s and period_start < %s and executed_at is null",
                              (now, day.isoformat(), self.account, book, day))
            return True

    def decision_attempt(self, token: int, now: datetime, book: str, day: datetime, attempts: int, client_order_id: str) -> None:
        with self.conn.transaction():
            self.store._check_token(token, now)
            self.conn.execute(f"update {TABLE} set attempts = %s, client_order_id = %s "
                              "where account = %s and book = %s and period_start = %s", (attempts, client_order_id, self.account, book, day))

    def planned(self, token: int, now: datetime, book: str, day: datetime, price: Decimal, bid: Decimal, ask: Decimal) -> None:
        with self.conn.transaction():
            self.store._check_token(token, now)
            self.conn.execute(f"update {TABLE} set planned_price = %s, quote_bid = %s, quote_ask = %s "
                              "where account = %s and book = %s and period_start = %s", (price, bid, ask, self.account, book, day))

    def finish_decision(self, token: int, now: datetime, book: str, day: datetime, outcome: str) -> None:
        with self.conn.transaction():
            self.store._check_token(token, now)
            self.conn.execute(f"update {TABLE} set executed_at = %s, outcome = %s "
                              "where account = %s and book = %s and period_start = %s and executed_at is null",
                              (now, outcome, self.account, book, day))
