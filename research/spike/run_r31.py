"""R31: RSI PowerZones (RSI4 <25 / add <20 / exit >55, above SMA200), pre-declared in
docs/research/r31-rsi-powerzones-plan.md.

    PYTHONPATH=research/spike uv run python research/spike/run_r31.py
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
from common import jsonable
from run_r21 import stats
from run_r29 import COSTS, ETH_WIN, WINDOWS, r10a_band, sim, spot_daily

OUT = Path("/mnt/project-files/r31-results")
IN1, IN2, OUT_LVL = 25.0, 20.0, 55.0


def rsi(c: pd.Series, n: int) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def system(df: pd.DataFrame, two_units: bool) -> tuple[pd.Series, list[dict]]:
    """s[i] = target weight after deciding at day i's close (filled at day i+1's open)."""
    c, o = df["close"], df["open"]
    sma200, r = c.rolling(200).mean(), rsi(c, 4)
    unit = 0.5 if two_units else 1.0
    n = len(c)
    s = np.zeros(n)
    trades: list[dict] = []
    units, fills, entry_i = 0, [], -1
    for i in range(n - 1):
        px_in = o.iloc[i + 1] * (1 + COSTS.slip_bps / 1e4)
        if units == 0:
            if np.isfinite(sma200.iloc[i]) and c.iloc[i] > sma200.iloc[i] and r.iloc[i] < IN1:
                units, fills, entry_i = 1, [px_in], i + 1
        elif r.iloc[i] > OUT_LVL:
            xp = o.iloc[i + 1] * (1 - COSTS.slip_bps / 1e4) * (1 - COSTS.fee)
            cost = np.mean([f / (1 - COSTS.fee) for f in fills])
            trades.append({"entry": c.index[entry_i], "exit": c.index[i + 1], "days": i + 1 - entry_i,
                           "units": units, "ret": xp / cost - 1,
                           "equity_ret": unit * sum(xp / (f / (1 - COSTS.fee)) - 1 for f in fills)})
            units = 0
        elif two_units and units == 1 and r.iloc[i] < IN2 and i + 1 > entry_i:
            units, fills = 2, [*fills, px_in]
        s[i] = units * unit
    return pd.Series(s, index=c.index), trades


def trade_stats(trades: list[dict], start: str, end: str) -> dict:
    t = [x for x in trades if pd.Timestamp(start) <= x["entry"] < pd.Timestamp(end)]
    if not t:
        return {"trades": 0}
    r = np.array([x["ret"] for x in t])
    e = np.array([x["equity_ret"] for x in t])
    gains, losses = e[e > 0].sum(), -e[e < 0].sum()
    return {"trades": len(r), "win_rate": float((r > 0).mean()), "avg_win": float(r[r > 0].mean()) if (r > 0).any() else 0.0,
            "avg_loss": float(r[r <= 0].mean()) if (r <= 0).any() else 0.0, "profit_factor": float(gains / losses) if losses else float("inf"),
            "worst": float(r.min()), "worst_equity": float(e.min()), "best": float(r.max()),
            "two_unit_trades": int(sum(x["units"] == 2 for x in t)), "avg_days": float(np.mean([x["days"] for x in t])),
            "max_days": int(max(x["days"] for x in t))}


def main() -> None:
    np.seterr(all="ignore")
    OUT.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    rep: dict = {"plan": "docs/research/r31-rsi-powerzones-plan.md", "commit": commit}
    btc = spot_daily("BTCUSDT")
    pz, tpz = system(btc, True)
    p1, tp1 = system(btc, False)
    w = r10a_band(btc["close"])
    weights = {"PZ alone": pz, "P100 alone": p1, "R10a": w, "R10a + PZ": w + (1 - w) * pz, "R10a + P100": w + (1 - w) * p1}
    for name, (s, e) in WINDOWS.items():
        cur = {k: sim(btc, v, s, e) for k, v in weights.items()}
        days = btc.loc[(btc.index >= s) & (btc.index < e)]
        qty = 10_000 * (1 - COSTS.fee) / (days["open"].iloc[0] * (1 + COSTS.slip_bps / 1e4))
        cur["BTC B&H"] = pd.concat([pd.Series([10_000.0], index=[days.index[0] - pd.Timedelta(days=1)]), qty * days["close"]])
        r = {k: stats(v) for k, v in cur.items()}
        r["_trades_PZ"], r["_trades_P100"] = trade_stats(tpz, s, e), trade_stats(tp1, s, e)
        r["_days_in_trade_PZ"] = int((pz.loc[s:e] > 0).sum())
        rep[name] = r
        pd.DataFrame(cur).to_csv(OUT / f"equity_btc_{name}.csv")
    pd.DataFrame(tpz).to_csv(OUT / "trades_btc_PZ.csv", index=False)
    pd.DataFrame(tp1).to_csv(OUT / "trades_btc_P100.csv", index=False)
    eth = spot_daily("ETHUSDT")
    se, te = system(eth, True)
    rep["ETH-1S"] = {"PZ alone": stats(sim(eth, se, *ETH_WIN)), "_trades_PZ": trade_stats(te, *ETH_WIN)}
    pd.DataFrame(te).to_csv(OUT / "trades_eth_PZ.csv", index=False)

    ft = rep["full"]["_trades_PZ"]
    rep["crit1_standalone"] = ft["win_rate"] >= 0.85 and ft["profit_factor"] >= 1.5
    combo = {}
    for k in ("R10a + PZ", "R10a + P100"):
        c = {}
        for wn in ("dev", "W-A", "C1"):
            a, b = rep[wn][k], rep[wn]["R10a"]
            need = 0.05 if wn in ("dev", "W-A") else 0.0
            c[wn] = a["sharpe"] >= b["sharpe"] + need and a["max_dd"] <= b["max_dd"] + 0.02
        combo[k] = {"windows": c, "pass": all(c.values())}
    rep["crit2_combo"] = combo
    (OUT / "report.json").write_text(json.dumps(jsonable(rep), indent=2))
    for name in (*WINDOWS, "ETH-1S"):
        print(name)
        for k, v in rep[name].items():
            if k.startswith("_"):
                print(f"  {k} {v}")
            else:
                print(f"  {k:12s} net {v['net']:+8.0%} {v['annual']:+6.0%}/yr dd {v['max_dd']:.1%} sh {v['sharpe']:.2f} "
                      f"years {({y: round(x * 100) for y, x in v['years'].items()})}")
    print("crit1", rep["crit1_standalone"], "crit2", combo)


if __name__ == "__main__":
    main()
