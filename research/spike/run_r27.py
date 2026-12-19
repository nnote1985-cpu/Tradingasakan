"""R27: F3 vs 3a (stored curves) and BTC/ETH rotation, pre-declared in docs/research/r27-f3-and-btc-eth-rotation-plan.md.

    PYTHONPATH=research/spike uv run python research/spike/run_r27.py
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

OUT = Path("/mnt/project-files/r27-results")
SPOT_BASE = "https://data.binance.vision/data/spot"
GUARD = pd.Timestamp("2022-01-01")          # C2, ETH-2 and ETH 2026 start here: never loaded
MOM = 90
WINDOWS = {"W-A": ("2018-04-11", "2020-04-15"), "C1": ("2020-04-15", "2022-01-01"), "full": ("2018-04-11", "2022-01-01")}
R15 = Path("/mnt/project-files/r15-results")
R20 = Path("/mnt/project-files/r20-results")


def spot_daily(sym: str) -> pd.DataFrame:
    d = Path(f"data/r27_spot/{sym}")
    (d / "raw").mkdir(parents=True, exist_ok=True)
    frames = []
    for y, m in _months(date(2018, 1, 1), date(2021, 12, 31)):
        inner, info = _download_zip(f"{SPOT_BASE}/monthly/klines/{sym}/1d/{sym}-1d-{y}-{m:02d}.zip", d / "raw")
        if info["status"] != "VERIFIED":
            raise RuntimeError(info)
        frames.append(parse_klines_csv(inner))
    s = pd.concat(frames).sort_index()
    s.index = s.index.tz_localize(None).floor("1D")
    s = s[~s.index.duplicated()]
    if s.index.max() >= GUARD:
        raise RuntimeError("reserved-data guard")
    return s


def band(c: pd.Series) -> pd.Series:
    sma = c.rolling(100, min_periods=100).mean()
    return latch(c, sma, lambda i: c.iloc[i] > sma.iloc[i] * (1 + BAND), lambda i: c.iloc[i] < sma.iloc[i] * (1 - BAND))


def rotation_targets(cb: pd.Series, ce: pd.Series) -> pd.DataFrame:
    """Target weights (BTC, ETH) decided at each close."""
    bb, be = band(cb), band(ce)
    mb, me = cb / cb.shift(MOM) - 1, ce / ce.shift(MOM) - 1
    wb = pd.Series(0.0, index=cb.index)
    we = pd.Series(0.0, index=cb.index)
    both = (bb == 1) & (be == 1)
    wb[(bb == 1) & ~both] = 1.0
    we[(be == 1) & ~both] = 1.0
    wb[both & (mb >= me)] = 1.0
    we[both & (me > mb)] = 1.0
    ok = bb.notna() & be.notna() & mb.notna() & me.notna()
    return pd.DataFrame({"BTC": wb.where(ok), "ETH": we.where(ok)})


def simulate_two(px: dict[str, pd.DataFrame], tw: pd.DataFrame, start: str, end: str, equity: float = 10_000.0,
                 costs: RegimeCosts = RegimeCosts()):
    """Two-coin spot book: weights decided at day d-1 close, traded at day d open (sells first)."""
    days = tw.index[(tw.index >= pd.Timestamp(start)) & (tw.index < pd.Timestamp(end))]
    tgt = tw.shift(1).reindex(days)
    if tgt.isna().any().any():
        raise RuntimeError("missing targets inside the window")
    cash, qty = equity, {"BTC": 0.0, "ETH": 0.0}
    marks, trades = [], []
    last = {k: np.nan for k in qty}
    for d in days:
        o = {k: px[k].at[d, "open"] for k in qty}
        eq_open = cash + sum(qty[k] * o[k] for k in qty)
        delta = {k: float(tgt.at[d, k]) * eq_open - qty[k] * o[k] for k in qty}
        for k in sorted(qty, key=lambda k: delta[k]):        # sells (negative) before buys
            if abs(delta[k]) <= 1e-9 * eq_open:
                continue
            if delta[k] < 0:
                p = o[k] * (1 - costs.slip_bps / 1e4)
                dq = min(-delta[k] / o[k], qty[k])
                cash += dq * p * (1 - costs.fee)
                qty[k] -= dq
                trades.append({"time": d, "coin": k, "side": "SELL", "price": p, "qty": dq})
            else:
                p = o[k] * (1 + costs.slip_bps / 1e4)
                spend = min(delta[k], cash)
                dq = spend * (1 - costs.fee) / p
                cash -= spend
                qty[k] += dq
                trades.append({"time": d, "coin": k, "side": "BUY", "price": p, "qty": dq})
        for k in qty:
            last[k] = px[k].at[d, "close"]
        marks.append(cash + sum(qty[k] * last[k] for k in qty))
    eq = pd.Series(marks, index=days)
    eq = pd.concat([pd.Series([equity], index=[days[0] - pd.Timedelta(days=1)]), eq])
    return eq, pd.DataFrame(trades)


def buy_and_hold(df: pd.DataFrame, start: str, end: str, equity: float = 10_000.0) -> pd.Series:
    days = df.loc[(df.index >= start) & (df.index < end)]
    qty = equity * (1 - 0.001) / (days["open"].iloc[0] * 1.0002)
    return pd.concat([pd.Series([equity], index=[days.index[0] - pd.Timedelta(days=1)]), qty * days["close"]])


def part_a() -> dict:
    out = {}
    for w in ("dev", "c1"):
        e15 = pd.read_csv(R15 / w / "equity.csv", index_col=0, parse_dates=True)
        e3a = pd.read_csv(R20 / w / "equity_s1.0.csv", index_col=0, parse_dates=True).iloc[:, 0]
        curves = {"R10a": e15["R10a"], "3a (R20 s=1.0)": e3a, "F3": e15["F3_r10a_plus_carry"],
                  "BTC B&H": e15["buy_and_hold"]}
        r = {k: stats(v) for k, v in curves.items()}
        a, b = np.log(curves["F3"]).diff(), np.log(e3a).diff()
        j = pd.concat([a, b], axis=1).dropna()
        r["_F3_vs_3a"] = {"daily_return_corr": float(j.corr().iloc[0, 1]),
                          "sharpe_gap": r["F3"]["sharpe"] - r["3a (R20 s=1.0)"]["sharpe"]}
        out[w] = r
    dv, c1 = out["dev"]["_F3_vs_3a"], out["c1"]["_F3_vs_3a"]
    out["separate_F3_book"] = bool((dv["sharpe_gap"] >= 0.05 and c1["sharpe_gap"] >= 0.05)
                                   or min(dv["daily_return_corr"], c1["daily_return_corr"]) < 0.98)
    return out


def part_b() -> tuple[dict, dict]:
    px = {"BTC": spot_daily("BTCUSDT"), "ETH": spot_daily("ETHUSDT")}
    idx = px["BTC"].index.intersection(px["ETH"].index)
    for k in px:
        px[k] = px[k].reindex(idx)
        if px[k][["open", "close"]].isna().any().any():
            raise RuntimeError(f"gaps in {k}")
    tw = rotation_targets(px["BTC"]["close"], px["ETH"]["close"])
    rb, re_ = band(px["BTC"]["close"]), band(px["ETH"]["close"])
    rep, curves_all = {}, {}
    for name, (s, e) in WINDOWS.items():
        cur: dict[str, pd.Series] = {}
        cur["ROT"], tr = simulate_two(px, tw, s, e)
        btc, _ = simulate_weights(px["BTC"], rb, pd.Timestamp(s), pd.Timestamp(e), equity=10_000.0, costs=RegimeCosts())
        eth, _ = simulate_weights(px["ETH"], re_, pd.Timestamp(s), pd.Timestamp(e), equity=10_000.0, costs=RegimeCosts())
        cur["EW (½ BTC R10a + ½ ETH R10a)"] = (btc + eth) / 2
        cur["BTC R10a"], cur["ETH R10a"] = btc, eth
        bb, be = buy_and_hold(px["BTC"], s, e), buy_and_hold(px["ETH"], s, e)
        cur["BTC B&H"], cur["ETH B&H"], cur["50/50 B&H"] = bb, be, (bb + be) / 2
        r = {k: stats(v) for k, v in cur.items()}
        w = tw.shift(1).reindex(cur["ROT"].index[1:])
        r["_ROT_detail"] = {"trades": int(len(tr)), "days_btc": int((w["BTC"] == 1).sum()),
                            "days_eth": int((w["ETH"] == 1).sum()), "days_cash": int(((w["BTC"] + w["ETH"]) == 0).sum()),
                            "coin_switches": int(((w["BTC"].diff() == -1) & (w["ETH"].diff() == 1)).sum()
                                                 + ((w["ETH"].diff() == -1) & (w["BTC"].diff() == 1)).sum())}
        rr, br, ew = r["ROT"], r["BTC R10a"], r["EW (½ BTC R10a + ½ ETH R10a)"]
        r["_criteria"] = {"1_sharpe_gt_btc_r10a": rr["sharpe"] > br["sharpe"],
                          "2_dd_le_btc_r10a_plus_5": rr["max_dd"] <= br["max_dd"] + 0.05,
                          "3_sharpe_gt_ew": rr["sharpe"] > ew["sharpe"]}
        rep[name] = r
        curves_all[name] = cur
        tr.to_csv(OUT / f"trades_rot_{name}.csv", index=False)
    rep["pass"] = all(all(rep[w]["_criteria"].values()) for w in ("W-A", "C1"))
    return rep, curves_all


def main() -> None:
    np.seterr(all="ignore")
    OUT.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    rep: dict = {"plan": "docs/research/r27-f3-and-btc-eth-rotation-plan.md", "commit": commit}
    rep["part_a"] = part_a()
    rep["part_b"], curves = part_b()
    for name, cur in curves.items():
        pd.DataFrame(cur).to_csv(OUT / f"equity_rot_{name}.csv")
    (OUT / "report.json").write_text(json.dumps(jsonable(rep), indent=2))
    for part in ("part_a", "part_b"):
        for w, r in rep[part].items():
            if not isinstance(r, dict):
                print(part, w, r)
                continue
            print(part, w)
            for k, v in r.items():
                if k.startswith("_"):
                    print(f"  {k} {v}")
                else:
                    print(f"  {k:32s} net {v['net']:+8.0%} {v['annual']:+6.0%}/yr dd {v['max_dd']:.1%} sh {v['sharpe']:.2f} "
                          f"years {({y: round(x * 100) for y, x in v['years'].items()})}")


if __name__ == "__main__":
    main()
