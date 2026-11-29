"""tn-systest-sma-v1: a fast moving-average cross that exists to exercise the Testnet order path (docs/systest-bot-plan.md).

It is not a trading idea and its profit or loss is not looked at. It trades often on purpose, so that
orders, fills, slippage, retries, restarts and the records in Supabase can be checked many times a day
instead of every two months (R10a flips about six times a year).

Rule, on closed 15-minute BTCUSDT Spot klines from Binance Mainnet (public REST, no key):

- target BTC weight 1 when SMA(fast) of the close is above SMA(slow), otherwise 0;
- decided once per closed bar; a bar the REST answer does not have yet means wait and ask again.

The answer is a :class:`~trading.contracts.strategy.TargetDecision` whose ``day`` is the bar's open time
(a ``datetime``, which is also a ``date``), so the period bot can key it by bar.
"""

from __future__ import annotations

import json
import urllib.parse
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pandas as pd

from trading.contracts.strategy import Market, StrategyInputs, TargetDecision

VERSION = "tn-systest-sma-v1"
SYMBOL = "BTCUSDT"
PERIOD = timedelta(minutes=15)
INTERVAL = "15m"
REST_KLINES = "https://api.binance.com/api/v3/klines"


def rest_klines(end_open: datetime, n: int) -> pd.DataFrame:
    """The ``n`` closed 15m Spot klines up to the one opened at ``end_open`` (fewer if it has not closed yet)."""
    from trading.market_data.binance_public import _get

    hi = int((end_open + PERIOD).timestamp() * 1000) - 1
    q = urllib.parse.urlencode({"symbol": SYMBOL, "interval": INTERVAL, "endTime": hi, "limit": n})
    rows = json.loads(_get(f"{REST_KLINES}?{q}", timeout=20) or b"[]")
    now_ms = datetime.now(UTC).timestamp() * 1000
    rows = [r for r in rows if r[6] < now_ms]                         # closed bars only
    idx = pd.DatetimeIndex([pd.Timestamp(int(r[0]), unit="ms", tz="UTC") for r in rows], name="open_time")
    return pd.DataFrame({"close": [float(r[4]) for r in rows]}, index=idx)


class SysTestSma:
    version = VERSION
    instrument = SYMBOL
    market = Market.SPOT
    period = PERIOD

    def __init__(self, fast: int = 5, slow: int = 20) -> None:
        if not 1 < fast < slow:
            raise ValueError(f"need 1 < fast < slow, got fast {fast}, slow {slow}")
        self.fast, self.slow = fast, slow

    def load(self, day: datetime) -> StrategyInputs:
        return StrategyInputs(bars=rest_klines(day, self.slow + 5))

    def decide(self, inputs: StrategyInputs, day: datetime, data_ready_at: datetime) -> TargetDecision | None:
        bars: pd.DataFrame = inputs.bars
        start = pd.Timestamp(day)
        if not len(bars) or bars.index[-1] < start:
            return None                                                # the bar has not closed yet: wait
        close = bars["close"][bars.index <= start]
        snap: dict[str, Any] = {"bar_open": start.isoformat(), "interval": INTERVAL, "fast": self.fast, "slow": self.slow,
                                "close": float(close.iloc[-1]), "bars": len(close)}
        weight: Decimal | None
        if len(close) < self.slow or close.index[-1] != start:
            weight, reason = None, f"only {len(close)} closed bars up to {start:%H:%M} (need {self.slow} ending at it)"
            snap.update(sma_fast=None, sma_slow=None)
        else:
            f, s = float(close.iloc[-self.fast:].mean()), float(close.iloc[-self.slow:].mean())
            snap.update(sma_fast=round(f, 2), sma_slow=round(s, 2))
            weight = Decimal(1) if f > s else Decimal(0)
            reason = f"{start:%H:%M} close {snap['close']:,.2f}: SMA{self.fast} {f:,.2f} {'>' if f > s else '<='} SMA{self.slow} {s:,.2f}"
        return TargetDecision.make(strategy_version=self.version, instrument=self.instrument, market=self.market, day=day,
                                   target_weight=weight, reason=reason, inputs=snap, data_ready_at=data_ready_at)
