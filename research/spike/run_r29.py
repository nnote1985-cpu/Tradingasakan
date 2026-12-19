"""R29: RSI2 uptrend dip (U) and bear-only bounce (B), pre-declared in docs/research/r29-rsi2-plan.md.

    PYTHONPATH=research/spike uv run python research/spike/run_r29.py
"""

from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from common import jsonable
from run_r10 import BAND, latch
from run_r21 import stats

from trading.market_data.binance_public import _download_zip, _months, parse_klines_csv
from trading.strategies.funding_overlay_v3 import simulate_weights
from trading.strategies.trend_regime_v2 import RegimeCosts

OUT = Path("/mnt/project-files/r29-results")
SPOT_BASE = "https://data.binance.vision/data/spot"
GUARD = {"BTCUSDT": pd.Timestamp("2026-01-01"), "ETHUSDT": pd.Timestamp("2022-01-01")}   # C2 / ETH-2 never loaded
END = {"BTCUSDT": date(2025, 12, 31), "ETHUSDT": date(2021, 12, 31)}
WINDOWS = {"W-A": ("2018-04-11", "2020-04-15"), "C1": ("2020-04-15", "2022-01-01"),
           "dev": ("2022-05-01", "2026-01-01"), "full": ("2018-04-11", "2026-01-01")}
ETH_WIN = ("2018-04-11", "2022-01-01")
RSI_IN, SLOPE, MAX_DAYS, STOP = 10.0, 20, 10, 0.10
COSTS = RegimeCosts()


def spot_daily(sym: str) -> pd.DataFrame:
    d = Path(f"data/r29_spot/{sym}")
    (d / "raw").mkdir(parents=True, exist_ok=True)
    frames = []
    for y, m in _months(date(2017, 8, 1), END[sym]):
        inner, info = _download_zip(f"{SPOT_BASE}/monthly/klines/{sym}/1d/{sym}-1d-{y}-{m:02d}.zip", d / "raw")
        if info["status"] != "VERIFIED":
            raise RuntimeError(info)
        frames.append(parse_klines_csv(inner))
    s = pd.concat(frames).sort_index()
    s.index = (s.index.tz_localize(None) if s.index.tz is not None else s.index).floor("1D")
    s = s[~s.index.duplicated()]
    if s.index.max() >= GUARD[sym]:
        raise RuntimeError("reserved-data guard")
    full = pd.date_range(s.index[0], s.index[-1], freq="1D")
    if len(full) != len(s):
        raise RuntimeError(f"{sym}: {len(full) - len(s)} missing days")
    return s


def rsi2(c: pd.Series) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=0.5, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=0.5, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def system(df: pd.DataFrame, kind: str) -> tuple[pd.Series, list[dict]]:
    """s[i] = 1 if the system holds BTC after deciding at day i's close; trades with fill prices."""
    c, o = df["close"], df["open"]
    sma200, sma5, r = c.rolling(200).mean(), c.rolling(5).mean(), rsi2(c)
    bear = (c < sma200) & (sma200 < sma200.shift(SLOPE))
    s = np.zeros(len(c))
    trades: list[dict] = []
    pos, entry_i, entry_px = False, -1, np.nan
    n = len(c)
    for i in range(n):
        if not pos:
            if not np.isfinite(sma200.iloc[i]) or i + 1 >= n:
                continue
            regime = c.iloc[i] > sma200.iloc[i] if kind == "U" else bool(bear.iloc[i])
            if regime and r.iloc[i] <= RSI_IN:
                pos, entry_i, entry_px = True, i + 1, o.iloc[i + 1] * (1 + COSTS.slip_bps / 1e4)
                s[i] = 1.0
        else:
            held = i - entry_i + 1
            out = c.iloc[i] > sma5.iloc[i]
            if kind == "B":
                out = out or held >= MAX_DAYS or c.iloc[i] <= entry_px * (1 - STOP)
            if out and i + 1 < n:
                xp = o.iloc[i + 1] * (1 - COSTS.slip_bps / 1e4)
                trades.append({"entry": c.index[entry_i], "exit": c.index[i + 1], "days": i + 1 - entry_i,
                               "ret": xp * (1 - COSTS.fee) ** 2 / entry_px - 1})
                pos = False
            else:
                s[i] = 1.0
    return pd.Series(s, index=c.index), trades


def r10a_band(c: pd.Series) -> pd.Series:
    sma = c.rolling(100, min_periods=100).mean()
    return latch(c, sma, lambda i: c.iloc[i] > sma.iloc[i] * (1 + BAND),
                 lambda i: c.iloc[i] < sma.iloc[i] * (1 - BAND)).fillna(0.0)


def trade_stats(trades: list[dict], start: str, end: str) -> dict:
    t = [x for x in trades if pd.Timestamp(start) <= x["entry"] < pd.Timestamp(end)]
    r = np.array([x["ret"] for x in t])
    if not len(r):
        return {"trades": 0}
    gains, losses = r[r > 0].sum(), -r[r < 0].sum()
    return {"trades": len(r), "win_rate": float((r > 0).mean()), "avg_ret": float(r.mean()),
            "profit_factor": float(gains / losses) if losses > 0 else float("inf"),
            "worst": float(r.min()), "best": float(r.max()), "avg_days": float(np.mean([x["days"] for x in t]))}


def sim(df: pd.DataFrame, w: pd.Series, start: str, end: str) -> pd.Series:
    return simulate_weights(df, w, pd.Timestamp(start), pd.Timestamp(end), equity=10_000.0, costs=COSTS)[0]


def main() -> None:
    np.seterr(all="ignore")
    OUT.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    rep: dict = {"plan": "docs/research/r29-rsi2-plan.md", "commit": commit}
    btc = spot_daily("BTCUSDT")
    su, tu = system(btc, "U")
    sb, tb = system(btc, "B")
    w = r10a_band(btc["close"])
    weights = {"U alone": su, "B alone": sb, "R10a": w, "R10a + U": w + (1 - w) * su, "R10a + B": w + (1 - w) * sb,
               "R10a + U + B": w + (1 - w) * np.maximum(su, sb)}
    for name, (s, e) in WINDOWS.items():
        cur = {k: sim(btc, v, s, e) for k, v in weights.items()}
        days = btc.loc[(btc.index >= s) & (btc.index < e)]
        qty = 10_000 * (1 - COSTS.fee) / (days["open"].iloc[0] * (1 + COSTS.slip_bps / 1e4))
        cur["BTC B&H"] = pd.concat([pd.Series([10_000.0], index=[days.index[0] - pd.Timedelta(days=1)]), qty * days["close"]])
        r = {k: stats(v) for k, v in cur.items()}
        r["_trades_U"], r["_trades_B"] = trade_stats(tu, s, e), trade_stats(tb, s, e)
        r["_days_in_trade"] = {"U": int(su.loc[s:e].sum()), "B": int(sb.loc[s:e].sum())}
        rep[name] = r
        pd.DataFrame(cur).to_csv(OUT / f"equity_btc_{name}.csv")
    pd.DataFrame(tu).to_csv(OUT / "trades_btc_U.csv", index=False)
    pd.DataFrame(tb).to_csv(OUT / "trades_btc_B.csv", index=False)
    eth = spot_daily("ETHUSDT")
    se, te = system(eth, "B")
    rep["ETH-1S B"] = {"B alone": stats(sim(eth, se, *ETH_WIN)), "_trades_B": trade_stats(te, *ETH_WIN)}
    pd.DataFrame(te).to_csv(OUT / "trades_eth_B.csv", index=False)

    full_b, yrs = rep["full"]["_trades_B"], rep["full"]["B alone"]["years"]
    crit = {"1_btc_full_net_pf_trades": rep["full"]["B alone"]["net"] > 0 and full_b.get("profit_factor", 0) >= 1.3
            and full_b["trades"] >= 15,
            "2_two_of_three_bear_years": sum(yrs.get(y, -1) >= 0 for y in (2018, 2022, 2025)) >= 2,
            "3_eth_net": rep["ETH-1S B"]["B alone"]["net"] > 0}
    rep["B_criteria"], rep["B_pass"] = crit, all(crit.values())
    combo = {}
    for k in ("R10a + U", "R10a + B", "R10a + U + B"):
        c = {}
        for wn in ("dev", "W-A", "C1"):
            a, b = rep[wn][k], rep[wn]["R10a"]
            need = 0.05 if wn in ("dev", "W-A") else 0.0
            c[wn] = a["sharpe"] >= b["sharpe"] + need and a["max_dd"] <= b["max_dd"] + 0.02
        combo[k] = {"windows": c, "pass": all(c.values())}
    rep["combo_criteria"] = combo
    (OUT / "report.json").write_text(json.dumps(jsonable(rep), indent=2))

    for name in (*WINDOWS, "ETH-1S B"):
        print(name)
        for k, v in rep[name].items():
            if k.startswith("_"):
                print(f"  {k} {v}")
            else:
                print(f"  {k:14s} net {v['net']:+8.0%} {v['annual']:+6.0%}/yr dd {v['max_dd']:.1%} sh {v['sharpe']:.2f} "
                      f"years {({y: round(x * 100) for y, x in v['years'].items()})}")
    print("B", crit, rep["B_pass"])
    print("combo", combo)


if __name__ == "__main__":
    main()
