"""Load the bars a spec needs and simulate it. Used by the research worker and by tests."""

from __future__ import annotations

from typing import Any

import pandas as pd

from trading.backtest_runs.dataset import MonthCache, load_h1
from trading.backtest_runs.engine import result_checksum, simulate
from trading.backtest_runs.spec import RunSpec


def run(spec: RunSpec, cache: MonthCache) -> dict[str, Any]:
    bars = load_h1(pd.Timestamp(spec.load_start_utc).tz_convert("UTC"), pd.Timestamp(spec.end_utc).tz_convert("UTC"), cache)
    result = simulate(spec, bars.h1)
    result["data"] = {"dataset_id": spec.dataset_id, "dataset_hash": bars.dataset_hash, "files": bars.files, "gaps": bars.gaps}
    result["checksum"] = result_checksum(result)
    return result
