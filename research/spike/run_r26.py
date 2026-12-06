"""R26: R10a (BTC params unchanged) on gold, pre-declared in docs/research/r26-gold-cross-asset-plan.md.

Data is not in the repo (LBMA terms forbid redistribution). Point GOLD_DIR at a folder with
lbma_gold_daily.csv and raw/ holding the unzipped data.binance.vision PAXGUSDT 1d spot klines and
XAUUSDT 1d perp klines + fundingRate files.

    GOLD_DIR=... PYTHONPATH=research/spike uv run python research/spike/run_r26.py
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
from common import jsonable

from trading.strategies.funding_overlay_v3 import simulate_weights
from trading.strategies.sma_band import band_state
from trading.strategies.trend_regime_v2 import RegimeCosts

GOLD = Path(os.environ["GOLD_DIR"])
OUT = Path(os.environ.get("R26_OUT", "/mnt/project-files/r26-results"))
FULL = ("1975-01-02", "2026-02-26")
SUBS = {"P1 1975-1999": ("1975-01-02", "2000-01-01"), "P2 2000-2012": ("2000-01-01", "2013-01-01"),
        "P3 2013-2026": ("2013-01-01", "2026-02-26")}
GP = ("2021-01-01", "2026-11-01")
# US short rate, % per year: JST Macrohistory `stir` to 2020, approximations after (plan).
RF_EXTRA = {2021: 0.05, 2022: 2.0, 2023: 5.1, 2024: 5.1, 2025: 4.2, 2026: 3.8}
SPOT_FEE = 0.001 + 2e-4          # per side, as RegimeCosts (fee + 2 bps slip)
FUT_FEE = 3e-4                   # per side
ROLL = 3e-4                      # per roll, 6 rolls a year while holding
TD = 252


def rf_daily(idx: pd.DatetimeIndex) -> pd.Series:
    jst = pd.read_csv(GOLD / "us_stir_jst.csv").set_index("year")["stir"].to_dict() | RF_EXTRA
    return pd.Series([jst[y] / 100 / TD for y in idx.year], index=idx)


def stats(eq: pd.Series, per_year: int, pos: pd.Series | None = None) -> dict:
    eq = eq.dropna()
    r = np.log(eq / eq.shift()).dropna()
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    ye = eq.groupby(eq.index.year).last()
    ys = np.r_[eq.iloc[0], ye.to_numpy()[:-1]]
    dd = (eq.cummax() - eq) / eq.cummax()
    hit10 = dd[dd >= 0.10]
    out = {"net": float(eq.iloc[-1] / eq.iloc[0] - 1), "annual": float((eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1),
           "sharpe": float(r.mean() / r.std() * np.sqrt(per_year)), "max_dd": float(dd.max()),
           "days_loss_gt_3pct": int((eq.pct_change() < -0.03).sum()),
           "first_dd_10pct": str(hit10.index[0].date()) if len(hit10) else None,
           "years": {int(y): float(v) for y, v in zip(ye.index, ye.to_numpy() / ys - 1, strict=True)}}
    if pos is not None:
        p = pos.reindex(eq.index).fillna(0.0)
        out["trades"] = int((p.diff().abs() > 0).sum())
        out["time_in_market"] = float((p != 0).mean())
    return out


def lbma() -> pd.Series:
    d = pd.read_csv(GOLD / "lbma_gold_daily.csv", parse_dates=["date"]).set_index("date")["gold_pm_usd"]
    d = d[d > 0].sort_index()
    return d[~d.index.duplicated()]


def run_lbma(fee_mult: float) -> tuple[dict, pd.DataFrame]:
    px = lbma()
    px = px[px.index >= "1974-01-01"]
    r = px.pct_change().fillna(0.0)
    rf = rf_daily(px.index)
    w_band = band_state(px, signed=False).fillna(0.0)
    sma = px.rolling(100, min_periods=100).mean()
    w_plain = (px > sma).astype(float).where(sma.notna(), 0.0)
    w_signed = band_state(px, signed=True)
    # decided at fix d, traded at fix d+1, so it earns the return d+1 -> d+2
    hold = {k: v.shift(2).fillna(0.0) for k, v in {"band": w_band, "plain": w_plain, "signed": w_signed}.items()}
    trade = {k: v.shift(1).fillna(0.0).diff().abs().fillna(0.0) for k, v in
             {"band": w_band, "plain": w_plain, "signed": w_signed}.items()}
    sf, ff, roll = SPOT_FEE * fee_mult, FUT_FEE * fee_mult, ROLL * fee_mult * 6 / TD
    daily = {
        "S1 pathA-plain spot": hold["plain"] * r - trade["plain"] * sf,
        "S2 R10a spot": hold["band"] * r - trade["band"] * sf,
        "S3 R10a spot + cash interest": hold["band"] * r + (1 - hold["band"]) * rf - trade["band"] * sf,
        "F1 R10a futures, collateral 0%": hold["band"] * (r - rf) - hold["band"] * roll - trade["band"] * ff,
        "F2 R10a futures, collateral T-bill": hold["band"] * (r - rf) + rf - hold["band"] * roll - trade["band"] * ff,
        "F3 signed L/S futures, collateral T-bill": hold["signed"] * (r - rf) + rf - hold["signed"].abs() * roll
                                                     - trade["signed"] * ff,
        "B-F futures buy & hold, collateral 0%": r - rf - roll,
    }
    pos = {"S1 pathA-plain spot": hold["plain"], "S2 R10a spot": hold["band"], "S3 R10a spot + cash interest": hold["band"],
           "F1 R10a futures, collateral 0%": hold["band"], "F2 R10a futures, collateral T-bill": hold["band"],
           "F3 signed L/S futures, collateral T-bill": hold["signed"]}
    rep: dict = {}
    curves = {}
    for win, (a, b) in {"FULL 1975-2026": FULL, **SUBS}.items():
        m = (px.index >= a) & (px.index < b)
        idx = px.index[m]
        rep[win] = {}
        bh = pd.Series(px[m].to_numpy() / px[m].iloc[0] * (1 - SPOT_FEE * fee_mult), index=idx)
        rep[win]["S0 buy & hold gold"] = stats(bh, TD)
        for k, dr in daily.items():
            eq = (1 + dr[m]).cumprod()
            rep[win][k] = stats(eq, TD, pos.get(k))
            if win.startswith("FULL"):
                curves[k] = eq
        if win.startswith("FULL"):
            curves["S0 buy & hold gold"] = bh
    return rep, pd.DataFrame(curves)


def binance_klines(prefix: str) -> pd.DataFrame:
    frames = []
    for f in sorted((GOLD / "raw").glob(f"{prefix}-1d-*.csv")):
        d = pd.read_csv(f, header=None)
        if not str(d.iloc[0, 0]).isdigit():
            d = d.iloc[1:]
        t = d[0].astype("int64")
        t = np.where(t > 1e14, t // 1000, t)       # spot moved to microseconds in 2025
        frames.append(pd.DataFrame({"open": d[1].astype(float).to_numpy(), "close": d[4].astype(float).to_numpy()},
                                   index=pd.to_datetime(t, unit="ms").floor("1D")))
    s = pd.concat(frames).sort_index()
    return s[~s.index.duplicated()]


def run_paxg(costs: RegimeCosts) -> tuple[dict, pd.DataFrame]:
    d = binance_klines("PAXGUSDT")
    w = band_state(d["close"], signed=False)
    a, b = pd.Timestamp(GP[0]), pd.Timestamp(GP[1])
    eq, tr = simulate_weights(d, w, a, b, equity=10_000.0, costs=costs)
    days = d.loc[(d.index >= a) & (d.index < b)]
    qty = 10_000 * (1 - costs.fee) / (days["open"].iloc[0] * (1 + costs.slip_bps / 1e4))
    bh = pd.concat([pd.Series([10_000.0], index=[days.index[0] - pd.Timedelta(days=1)]), qty * days["close"]])
    pos = w.shift(1).reindex(eq.index).fillna(0.0)
    return ({"S0 buy & hold PAXG": stats(bh, 365), "S2 R10a spot PAXG": stats(eq, 365, pos) | {"fills": int(len(tr))}},
            pd.DataFrame({"S0": bh, "S2": eq}))


def funding_summary() -> dict:
    frames = [pd.read_csv(f) for f in sorted((GOLD / "raw").glob("XAUUSDT-fundingRate-*.csv"))]
    f = pd.concat(frames)
    f["t"] = pd.to_datetime(f["calc_time"], unit="ms")
    days = (f["t"].max() - f["t"].min()).days or 1
    total = float(f["last_funding_rate"].sum())
    return {"from": str(f["t"].min().date()), "to": str(f["t"].max().date()), "events": int(len(f)),
            "interval_hours": sorted(f["funding_interval_hours"].unique().tolist()),
            "sum": total, "annualised_long_pays": total / days * 365,
            "share_positive": float((f["last_funding_rate"] > 0).mean())}


def passes(s: dict, bh: dict) -> bool:
    return bool(s["net"] > 0 and (s["sharpe"] > bh["sharpe"] or s["max_dd"] <= 0.5 * bh["max_dd"]))


def main() -> None:
    np.seterr(all="ignore")
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "report.json").exists():
        raise SystemExit("R26 already ran; see report.json")
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    rep: dict = {"plan": "docs/research/r26-gold-cross-asset-plan.md", "commit": commit}
    rep["lbma"], curves = run_lbma(1.0)
    rep["lbma_costs_x2"], _ = run_lbma(2.0)
    rep["paxg"], pcurves = run_paxg(RegimeCosts())
    rep["paxg_costs_x2"], _ = run_paxg(RegimeCosts(fee=0.002, slip_bps=4.0))
    rep["xauusdt_funding"] = funding_summary()
    L = rep["lbma"]
    v = {w: passes(L[w]["S2 R10a spot"], L[w]["S0 buy & hold gold"]) for w in L}
    subs_ok = sum(v[w] for w in SUBS)
    pg = passes(rep["paxg"]["S2 R10a spot PAXG"], rep["paxg"]["S0 buy & hold PAXG"])
    rep["verdict"] = {"S2_pass_by_window": v, "S2_pass_paxg": pg,
                      "R10a_works_on_gold": bool(v["FULL 1975-2026"] and subs_ok >= 2 and pg)}
    curves.to_csv(OUT / "equity_lbma.csv")
    pcurves.to_csv(OUT / "equity_paxg.csv")
    (OUT / "report.json").write_text(json.dumps(jsonable(rep), indent=2))
    for part in ("lbma", "lbma_costs_x2"):
        print(f"== {part}")
        for w, rows in rep[part].items():
            print(f"  -- {w}")
            for k, s in rows.items():
                print(f"    {k:42s} {s['annual']:+6.1%}/yr sh {s['sharpe']:5.2f} dd {s['max_dd']:5.1%} "
                      f"tr {s.get('trades', '-')!s:>4} in {s.get('time_in_market', 1):.0%} d>3% {s['days_loss_gt_3pct']}")
    for part in ("paxg", "paxg_costs_x2"):
        print(f"== {part}")
        for k, s in rep[part].items():
            print(f"    {k:42s} {s['annual']:+6.1%}/yr sh {s['sharpe']:5.2f} dd {s['max_dd']:5.1%} "
                  f"tr {s.get('trades', '-')} years {({y: round(x * 100) for y, x in s['years'].items()})}")
    print("funding", rep["xauusdt_funding"])
    print("verdict", rep["verdict"])


if __name__ == "__main__":
    main()
