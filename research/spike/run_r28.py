"""R28: R10a band on SMA50/100/200 at once, pre-declared in docs/research/r28-sma-ensemble-plan.md.

    PYTHONPATH=research/spike uv run python research/spike/run_r28.py
"""

from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import run_r15
from common import jsonable
from run_r10 import BAND, latch
from run_r21 import stats

from trading.alerts.risk_check import signals
from trading.market_data.binance_public import _download_zip, _months, parse_klines_csv
from trading.strategies.funding_overlay_v3 import simulate_weights
from trading.strategies.trend_regime_v2 import RegimeCosts

OUT = Path("/mnt/project-files/r28-results")
LENGTHS = (50, 100, 200)
WIN = {
    "dev": {**run_r15.WINDOWS["dev"], "data": (date(2021, 6, 1), date(2025, 12, 31)),
            "perp_dir": "data/r28_um_dev", "spot_dir": "data/r28_spot_dev"},
    "c1": {**run_r15.WINDOWS["c1"], "data": (date(2020, 1, 1), date(2021, 12, 31)),
           "perp_dir": "data/r28_um_c1", "spot_dir": "data/r28_spot_c1"},
}
WARMUP_SPOT = {"c1": (date(2019, 6, 1), date(2019, 12, 31))}   # perp 1h archive starts 2020-01: spot closes for SMA warm-up only


def warmup_closes(name: str) -> pd.Series:
    if name not in WARMUP_SPOT:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    a, b = WARMUP_SPOT[name]
    d = Path(f"data/r28_warmup_{name}")
    (d / "raw").mkdir(parents=True, exist_ok=True)
    frames = []
    for y, m in _months(a, b):
        inner, info = _download_zip(f"{run_r15.SPOT_BASE}/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-{y}-{m:02d}.zip", d / "raw")
        if info["status"] != "VERIFIED":
            raise RuntimeError(info)
        frames.append(parse_klines_csv(inner))
    s = pd.concat(frames).sort_index()["close"]
    s.index = s.index.tz_localize(None).floor("1D") if s.index.tz is not None else s.index.floor("1D")
    return s[~s.index.duplicated()]


def band(c: pd.Series, n: int) -> pd.Series:
    sma = c.rolling(n, min_periods=n).mean()
    return latch(c, sma, lambda i: c.iloc[i] > sma.iloc[i] * (1 + BAND), lambda i: c.iloc[i] < sma.iloc[i] * (1 - BAND))


def run(name: str) -> tuple[dict, pd.DataFrame]:
    win = WIN[name]
    start, end = win["range"]
    daily, _spot, fd, info = run_r15.market(win)
    sig = signals(daily, fd)
    w0 = warmup_closes(name)
    c = pd.concat([w0[w0.index < sig.index[0]], sig["close"]])
    fund = sig["funding_hot"].map({True: 0.5, False: 1.0}).astype(float)
    b = {n: band(c, n).reindex(sig.index) for n in LENGTHS}
    if any(b[n].loc[pd.Timestamp(start) - pd.Timedelta(days=1):].iloc[:1].isna().any() for n in LENGTHS):
        raise RuntimeError("SMA not warmed up at the window start")
    weights = {"E (50/100/200)": fund * sum(b.values()) / len(LENGTHS), "R10a": fund * b[100],
               "band50 only": fund * b[50], "band200 only": fund * b[200]}
    rep: dict = {"data": info}
    curves = {}
    for k, w in weights.items():
        eq, tr = simulate_weights(daily, w, pd.Timestamp(start), pd.Timestamp(end), equity=10_000.0, costs=RegimeCosts())
        eq2, _ = simulate_weights(daily, w, pd.Timestamp(start), pd.Timestamp(end), equity=10_000.0,
                                  costs=RegimeCosts(fee=0.002, slip_bps=4.0))
        curves[k] = eq
        rep[k] = {**stats(eq), "trades": int(len(tr)), "costs_x2": stats(eq2)}
    curves["BTC B&H"] = run_r15.buy_and_hold(_spot, start, end, run_r15.Costs())
    rep["BTC B&H"] = stats(curves["BTC B&H"])
    return rep, pd.DataFrame(curves)


def main() -> None:
    np.seterr(all="ignore")
    OUT.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    rep: dict = {"plan": "docs/research/r28-sma-ensemble-plan.md", "commit": commit}
    for name in ("dev", "c1"):
        rep[name], cur = run(name)
        cur.to_csv(OUT / f"equity_{name}.csv")
    d, c1 = rep["dev"], rep["c1"]
    e, r = "E (50/100/200)", "R10a"
    rep["criteria"] = {
        "1_dev_sharpe_plus_0.05_and_dd": d[e]["sharpe"] >= d[r]["sharpe"] + 0.05 and d[e]["max_dd"] <= d[r]["max_dd"],
        "2_dev_costs_x2_sharpe": d[e]["costs_x2"]["sharpe"] > d[r]["costs_x2"]["sharpe"],
        "3_c1_sharpe_and_dd_plus_3": c1[e]["sharpe"] >= c1[r]["sharpe"] and c1[e]["max_dd"] <= c1[r]["max_dd"] + 0.03,
    }
    rep["pass"] = all(rep["criteria"].values())
    (OUT / "report.json").write_text(json.dumps(jsonable(rep), indent=2))
    for name in ("dev", "c1"):
        print(name)
        for k, v in rep[name].items():
            if k == "data":
                continue
            x2 = f" x2 sh {v['costs_x2']['sharpe']:.2f}" if "costs_x2" in v else ""
            print(f"  {k:16s} net {v['net']:+7.0%} {v['annual']:+5.0%}/yr dd {v['max_dd']:.1%} sh {v['sharpe']:.2f}{x2} "
                  f"trades {v.get('trades', '-')} years {({y: round(x * 100) for y, x in v['years'].items()})}")
    print(rep["criteria"], "PASS" if rep["pass"] else "FAIL")


if __name__ == "__main__":
    main()
