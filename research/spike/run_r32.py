"""R32: R7 and R11 on ETHUSDT perp, ETH-1F (2020-04-15 -> 2022-01-01), pre-declared in
docs/research/r32-eth1-r7-r11-plan.md. BTC parameters unchanged; run once.

    PYTHONPATH=research/spike uv run python research/spike/run_r32.py
"""

from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import run_r7
import run_r11
from common import jsonable
from run_r21 import stats

from trading.market_data.binance_public import download, load, load_funding
from trading.strategies.trend_breakout_v1 import regularize_h1
from trading.strategies.trend_regime_v2 import daily_bars

SYM = "ETHUSDT"
DATA = Path("data/eth_um_r32")
START, END = "2020-04-15", "2022-01-01"
OUT = Path("/mnt/project-files/r32-results")
R21 = Path("/mnt/project-files/r21-results/report.json")


def market() -> tuple[pd.DataFrame, pd.Series, dict]:
    man = download(SYM, date(2020, 1, 1), date(2021, 12, 31), DATA, intervals=("1h",))
    bad = [f for f in man["files"] if f["status"] != "VERIFIED"]
    if bad:
        raise RuntimeError(f"unverified files: {bad[:3]}")
    h1_raw = load(DATA, SYM, "1h")
    if h1_raw.index.max() >= pd.Timestamp("2022-01-01", tz="UTC"):
        raise RuntimeError("ETH-2 guard")
    d = daily_bars(h1_raw)
    h1 = regularize_h1(h1_raw)
    g = h1.groupby(h1.index.floor("1D"))
    d["high"], d["low"] = g["high"].max(), g["low"].min()
    d.loc[~d["valid"], ["high", "low"]] = np.nan
    f = load_funding(DATA, SYM)
    return d, f.groupby(f.index.floor("1D")).sum(), man


def main() -> None:
    np.seterr(all="ignore")
    OUT.mkdir(parents=True, exist_ok=True)
    daily, funding, man = market()
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    rep: dict = {"plan": "docs/research/r32-eth1-r7-r11-plan.md", "commit": commit, "window": [START, END],
                 "files": len(man["files"]), "coverage": {k: v for k, v in man.items() if k.startswith("coverage")}, "runs": {}}
    curves = {}
    base = run_r7.side_state
    for name, fn in (("R7", base), ("R11", run_r11.band_side)):
        run_r7.side_state = fn
        eq, trades, st = run_r7.simulate(daily, funding, START, END)
        curves[name] = eq
        trades.to_csv(OUT / f"trades_{name}.csv", index=False)
        rep["runs"][name] = {**stats(eq), "flips": int((trades["action"] == "open").sum()) if len(trades) else 0, **st}
    run_r7.side_state = base
    bh = run_r7.buy_and_hold(daily, START, END)
    curves["B&H (perp prices)"] = bh
    rep["runs"]["B&H (perp prices)"] = stats(bh)
    pd.DataFrame(curves).to_csv(OUT / "equity.csv")
    r7, r11, b = rep["runs"]["R7"], rep["runs"]["R11"], rep["runs"]["B&H (perp prices)"]
    rep["verdict"] = {
        "R7_rule_R7": bool(r7["net"] > 0 and r7["sharpe"] > b["sharpe"]),
        "R7_rule_R11": bool(r11["net"] > 0 and r11["sharpe"] > b["sharpe"]),
        "R11_better_than_R7": bool(r11["sharpe"] > r7["sharpe"] and r11["max_dd"] <= r7["max_dd"] and r11["net"] > 0),
    }
    rep["r21_same_window"] = json.loads(R21.read_text())["eth_1f"]
    (OUT / "report.json").write_text(json.dumps(jsonable(rep), indent=2))
    allr = {**rep["runs"], **{f"[R21] {k}": v for k, v in rep["r21_same_window"].items()}}
    for k, v in allr.items():
        print(f"{k:38s} net {v['net']:+8.0%} {v['annual']:+6.0%}/yr dd {v['max_dd']:.0%} sh {v['sharpe']:.2f} "
              f"Q+ {v['quarters_non_negative']} years {({y: round(x * 100) for y, x in v['years'].items()})}")
    for k in ("R7", "R11"):
        v = rep["runs"][k]
        print(k, {x: v[x] for x in ("flips", "days_long", "days_short", "fees", "funding_paid", "ret_long_days",
                                    "ret_short_days", "liquidated")})
    print(rep["verdict"])


if __name__ == "__main__":
    main()
