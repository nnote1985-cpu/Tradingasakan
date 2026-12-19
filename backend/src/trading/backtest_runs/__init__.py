"""Backtests run from a saved bot-profile draft revision (docs/backtest-runs-plan.md).

``dataset`` loads checksum-verified BTCUSDT spot 1h bars, ``spec`` freezes a draft
revision into a run spec, ``engine`` simulates it. Nothing here places orders or
reads exchange credentials.
"""
