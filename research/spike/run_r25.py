"""R25: R10a with two decisions a day (12H), pre-declared in docs/research/r25-12h-decisions-plan.md.
Development window only (2022-05-01 -> 2026-01-01).

    PYTHONPATH=research/spike uv run python research/spike/run_r25.py
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
from common import jsonable, load_config
from run_r10 import BAND, latch

from trading.alerts.risk_check import signals
from trading.evaluation.metrics import daily_log_returns, max_drawdown, sharpe
from trading.market_data.binance_public import load, load_funding
from trading.strategies.funding_overlay_v3 import simulate_weights
from trading.strategies.trend_breakout_v1 import regularize_h1
from trading.strategies.trend_regime_v2 import RegimeCosts, daily_bars

EQUITY = 10_000.0
START, END = pd.Timestamp("2022-05-01"), pd.Timestamp("2026-01-01")
YEARS = [("2022 (May-Dec)", "2022-05-01", "2023-01-01"), ("2023", "2023-01-01", "2024-01-01"),
         ("2024", "2024-01-01", "2025-01-01"), ("2025", "2025-01-01", "2026-01-01")]
H12 = pd.Timedelta(hours=12)
DAY = pd.Timedelta(days=1)
OUT = Path("/mnt/project-files/r25-results")


def naive(x):
    if x.index.tz is not None:
        x = x.copy()
        x.index = x.index.tz_localize(None)
    return x


def bars(h1: pd.DataFrame, key: pd.DatetimeIndex, n: int) -> pd.DataFrame:
    g = h1.groupby(key)
    b = pd.DataFrame({"open": g["open"].first(), "close": g["close"].last(), "n": g["valid"].sum()})
    b.loc[b["n"] != n, ["open", "close"]] = np.nan
    return b.drop(columns="n")


def band_state(c: pd.Series, sma: pd.Series) -> pd.Series:
    return latch(c, sma, lambda i: c.iloc[i] > sma.iloc[i] * (1 + BAND), lambda i: c.iloc[i] < sma.iloc[i] * (1 - BAND))


def simulate(b12: pd.DataFrame, w: pd.Series, costs: RegimeCosts) -> tuple[pd.Series, dict]:
    """w indexed by 12H bar start, decided at that bar's close, traded at the next bar's open."""
    grid = b12.index[(b12.index >= START) & (b12.index < END)]
    target = w.reindex(b12.index).ffill().shift(1).reindex(grid)
    cash, qty, last_px = EQUITY, 0.0, np.nan
    marks, trades, fees = [], 0, 0.0
    for t in grid:
        o, c = b12.at[t, "open"], b12.at[t, "close"]
        tw = target.loc[t]
        if np.isfinite(o) and np.isfinite(tw):
            eq_open = cash + qty * o
            dv = tw * eq_open - qty * o
            if abs(dv) > 1e-9 * eq_open:
                trades += 1
                if dv > 0:
                    spend = min(dv, cash)
                    qty += spend * (1 - costs.fee) / (o * (1 + costs.slip_bps / 1e4))
                    cash -= spend
                    fees += spend * costs.fee
                else:
                    dq = min(-dv / o, qty)
                    proceeds = dq * o * (1 - costs.slip_bps / 1e4)
                    cash += proceeds * (1 - costs.fee)
                    qty -= dq
                    fees += proceeds * costs.fee
        if np.isfinite(c):
            last_px = c
        marks.append(cash + qty * (last_px if np.isfinite(last_px) else 0.0))
    eq12 = pd.Series(marks, index=grid + H12)            # mark at each bar close
    daily = eq12[eq12.index.hour == 0]
    daily = pd.concat([pd.Series([EQUITY], index=[START]), daily])
    return daily, {"trades": trades, "fees_usdt": fees, "worst_12h_dd": max_drawdown(eq12)}


def metrics(eq: pd.Series) -> dict:
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    return {"net_return": float(eq.iloc[-1] / eq.iloc[0] - 1), "cagr": float((eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1),
            "sharpe": sharpe(daily_log_returns(eq)), "max_dd": max_drawdown(eq)}


def main() -> None:
    np.seterr(all="ignore")
    cfg = load_config("configs/spike.json")
    d = Path(cfg["data_dir"])
    raw = load(d, "BTCUSDT", "1h")
    h1 = naive(regularize_h1(raw))
    f = naive(load_funding(d, "BTCUSDT"))
    fd = f.groupby(f.index.floor("1D")).sum()

    daily = naive(daily_bars(raw))
    sig = signals(daily, fd)
    fund_day = sig["funding_hot"].map({True: 0.5, False: 1.0}).astype(float)    # known at day's close

    b12 = bars(h1, h1.index.floor("12h"), 12)
    close_t = b12.index + H12
    # funding multiplier known at each 12H close = last completed UTC day
    fund12 = pd.Series(fund_day.reindex(close_t.floor("1D") - DAY).to_numpy(), index=b12.index)

    def on12(day_series: pd.Series, offset: pd.Timedelta) -> pd.Series:
        """Put a value decided at (day start + 1 day) onto the 12H bar that closes then."""
        s = day_series.copy()
        s.index = s.index + DAY + offset - H12
        return s.reindex(b12.index)

    w: dict[str, pd.Series] = {}
    states: dict[str, pd.Series] = {}
    # D_daily: frozen R10a
    st_d = band_state(sig["close"], sig["sma100"])
    states["D_daily"] = on12(st_d, pd.Timedelta(0))
    w["D_daily"] = on12(st_d * fund_day, pd.Timedelta(0))
    # D_noon: same rule on 12:00->12:00 days
    noon = bars(h1, (h1.index - H12).floor("1D"), 24)
    c_n = noon["close"].reindex(pd.date_range(noon.index.min(), noon.index.max(), freq="1D"))
    st_n = band_state(c_n, c_n.rolling(100, min_periods=100).mean())
    fund_noon = pd.Series(fund_day.reindex(c_n.index).to_numpy(), index=c_n.index)   # day d ends d+1 12:00, last UTC day = d
    states["D_noon"] = on12(st_n, H12)
    w["D_noon"] = on12(st_n * fund_noon, H12)
    # A: 12H closes vs SMA on 12H closes
    c12 = b12["close"]
    for n in (200, 180, 220):
        st = band_state(c12, c12.rolling(n, min_periods=n).mean())
        key = "A_12h_sma200" if n == 200 else f"A_sens_sma{n}"
        states[key], w[key] = st, st * fund12
    # B: daily SMA100 (completed days) vs price at every 12H close
    sma_known = pd.Series(sig["sma100"].reindex(close_t.floor("1D") - DAY).to_numpy(), index=b12.index)
    st_b = band_state(c12, sma_known)
    states["B_daily_sma_2x"], w["B_daily_sma_2x"] = st_b, st_b * fund12
    w["buy_and_hold"] = pd.Series(1.0, index=b12.index)

    in_win = (b12.index >= START) & (b12.index < END)
    rep: dict = {"plan": "docs/research/r25-12h-decisions-plan.md",
                 "commit": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
                 "window": [str(START.date()), str(END.date())],
                 "data": {"bars_12h_in_window": int(in_win.sum()), "invalid_12h_bars": int(b12["close"][in_win].isna().sum()),
                          **{f"{k}_weight_missing": int(v[in_win].isna().sum()) for k, v in w.items()}},
                 "state_changes": {k: int((s[in_win].dropna().diff().abs() > 0).sum()) for k, s in states.items()},
                 "runs": {}}
    # cross-check: D_daily through this 12H simulator vs the frozen daily simulator
    eq_ref, _ = simulate_weights(daily, st_d * fund_day, START, END, equity=EQUITY, costs=RegimeCosts())
    curves = {}
    for cname, costs in (("base_costs", RegimeCosts()), ("costs_x2", RegimeCosts(fee=0.002, slip_bps=4.0))):
        rep["runs"][cname] = {}
        for k, ws in w.items():
            eq, extra = simulate(b12, ws, costs)
            r = metrics(eq) | extra
            r["years"] = {y: metrics(eq[(eq.index >= pd.Timestamp(a)) & (eq.index <= pd.Timestamp(b))]) for y, a, b in YEARS}
            rep["runs"][cname][k] = r
            if cname == "base_costs":
                curves[k] = eq
    rep["crosscheck_D_daily"] = {"frozen_daily_sim": metrics(eq_ref), "this_12h_sim": {
        k: rep["runs"]["base_costs"]["D_daily"][k] for k in ("net_return", "sharpe", "max_dd")}}

    verdict = {}
    for cand in ("A_12h_sma200", "B_daily_sma_2x"):
        ok_all = True
        detail = {}
        for cname in ("base_costs", "costs_x2"):
            R, D, N = (rep["runs"][cname][x] for x in (cand, "D_daily", "D_noon"))
            yrs_ok = sum(R["years"][y]["sharpe"] >= D["years"][y]["sharpe"] for y, *_ in YEARS)
            noise = abs(D["sharpe"] - N["sharpe"])
            c = {"sharpe_gt": R["sharpe"] > D["sharpe"], "dd_ok": R["max_dd"] <= D["max_dd"] + 0.02,
                 "years_ok": yrs_ok, "years_ge_3": yrs_ok >= 3, "gap": R["sharpe"] - D["sharpe"], "clock_noise": noise,
                 "beyond_noise": R["sharpe"] - D["sharpe"] > noise}
            c["pass"] = c["sharpe_gt"] and c["dd_ok"] and c["years_ge_3"] and c["beyond_noise"]
            ok_all &= c["pass"]
            detail[cname] = c
        verdict[cand] = {"beats_daily": ok_all, **detail}
    rep["verdict"] = verdict
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(jsonable(rep), indent=2))
    pd.DataFrame(curves).to_csv(OUT / "equity_dev_daily_marks.csv")
    pd.DataFrame({k: v[in_win] for k, v in states.items()}).to_csv(OUT / "states_12h.csv")

    print("crosscheck", json.dumps(jsonable(rep["crosscheck_D_daily"])))
    print("data", rep["data"])
    for cname, runs in rep["runs"].items():
        print(cname)
        for k, r in runs.items():
            ys = " ".join(f"{r['years'][y]['sharpe']:.2f}" for y, *_ in YEARS)
            print(f"  {k:16s} net {r['net_return']:+.0%} cagr {r['cagr']:+.1%} sh {r['sharpe']:.2f} dd {r['max_dd']:.1%} "
                  f"trades {r['trades']:3d} fees {r['fees_usdt']:6.0f} | yrs {ys} | switches {rep['state_changes'].get(k, '-')}")
    print(json.dumps(jsonable(verdict), indent=1))


if __name__ == "__main__":
    main()
