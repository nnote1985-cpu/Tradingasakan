"""R30: long after a long flush (OI) and hour-of-week seasonality, pre-declared in
docs/research/r30-flush-and-hour-of-week-plan.md.

    PYTHONPATH=research/spike uv run python research/spike/run_r30.py
"""

from __future__ import annotations

import io
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from common import jsonable
from run_r21 import stats

from trading.market_data.binance_public import _download_zip, _months, download, load, load_funding, parse_klines_csv
from trading.strategies.funding_overlay_v3 import simulate_weights
from trading.strategies.trend_regime_v2 import RegimeCosts

OUT = Path("/mnt/project-files/r30-results")
GUARD = pd.Timestamp("2026-01-01", tz="UTC")
UM = "https://data.binance.vision/data/futures/um"
SPOT = "https://data.binance.vision/data/spot"
R15 = Path("/mnt/project-files/r15-results")
R20 = Path("/mnt/project-files/r20-results")

FLUSH_ATR, OI_DROP, FUND_MAX, WIN_H, ARM_H = 3.0, 0.05, 0.00005, 4, 4
SL_ATR, TP1, TP2, TIME_STOP_H, RISK = 0.3, 0.5, 0.786, 24, 0.01
TAKER, SLIP, DAILY_CAP, KILL = 0.0005, 0.0005, 0.03, 0.15
P1_WIN = {"dev": ("2022-05-01", "2026-01-01"), "c1_part": ("2020-09-15", "2022-01-01")}

LOOKBACK_W, T_MIN, WIN_MIN = 52, 2.0, 0.55
SPOT_COSTS = RegimeCosts()
P2_WIN = {"dev": ("2022-05-01", "2026-01-01"), "c1": ("2020-04-15", "2022-01-01")}


# ---------------------------------------------------------------- data

def perp() -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, dict]:
    d = Path("data/r30_um")
    man = download("BTCUSDT", date(2020, 8, 1), date(2025, 12, 31), d, intervals=("1h", "15m"))
    bad = [f for f in man["files"] if f["status"] != "VERIFIED"]
    if bad:
        raise RuntimeError(bad[:3])
    h1, m15, f = load(d, "BTCUSDT", "1h"), load(d, "BTCUSDT", "15m"), load_funding(d, "BTCUSDT")
    for x in (h1, m15, f):
        if x.index.max() >= GUARD:
            raise RuntimeError("C2 guard")
    return h1, m15, f, {k: man[k] for k in man if k.startswith("coverage")}


def open_interest() -> tuple[pd.Series, dict]:
    raw = Path("data/r30_metrics/raw")
    raw.mkdir(parents=True, exist_ok=True)
    days = pd.date_range("2020-09-01", "2025-12-31", freq="1D")

    def get(dd):
        return _download_zip(f"{UM}/daily/metrics/BTCUSDT/BTCUSDT-metrics-{dd:%Y-%m-%d}.zip", raw)

    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(get, days))
    status = pd.Series([i["status"] for _, i in res]).value_counts().to_dict()
    frames = []
    for inner, _ in res:
        if inner is None:
            continue
        df = pd.read_csv(io.BytesIO(inner))
        frames.append(df[["create_time", "sum_open_interest"]])
    oi = pd.concat(frames)
    oi["t"] = pd.to_datetime(oi["create_time"], utc=True)
    s = oi.drop_duplicates("t").set_index("t")["sum_open_interest"].astype(float).sort_index()
    s = s[s > 0]
    if s.index.max() >= GUARD:
        raise RuntimeError("C2 guard")
    return s, {"files": status, "coverage": [str(s.index[0]), str(s.index[-1]), int(len(s))]}


def spot_1h() -> pd.DataFrame:
    d = Path("data/r30_spot1h/raw")
    d.mkdir(parents=True, exist_ok=True)
    frames = []
    for y, m in _months(date(2019, 4, 1), date(2025, 12, 31)):
        inner, info = _download_zip(f"{SPOT}/monthly/klines/BTCUSDT/1h/BTCUSDT-1h-{y}-{m:02d}.zip", d)
        if info["status"] != "VERIFIED":
            raise RuntimeError(info)
        frames.append(parse_klines_csv(inner))
    s = pd.concat(frames).sort_index()
    s = s[~s.index.duplicated()]
    if s.index.max() >= GUARD:
        raise RuntimeError("C2 guard")
    s.index = s.index.tz_localize(None)
    return s.reindex(pd.date_range(s.index[0], s.index[-1], freq="1h"))


# ---------------------------------------------------------------- part 1

def flush_events(h1: pd.DataFrame, oi: pd.Series, f: pd.Series) -> pd.DataFrame:
    """One row per 1h bar whose close is a qualifying flush; indexed by the bar's close time."""
    h1 = h1.copy()
    pc = h1["close"].shift()
    tr = pd.concat([h1["high"] - h1["low"], (h1["high"] - pc).abs(), (h1["low"] - pc).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
    hh = h1["high"].rolling(WIN_H).max()
    ll = h1["low"].rolling(WIN_H).min()
    atr_ref = atr.shift(WIN_H)
    close_t = h1.index + pd.Timedelta(hours=1)
    start_t = h1.index - pd.Timedelta(hours=WIN_H - 1)
    oi_max = oi.rolling(f"{WIN_H}h", closed="both").max()
    peak = oi_max.reindex(close_t, method="ffill").to_numpy()
    now = oi.reindex(close_t, method="ffill").to_numpy()
    oi_ok_cov = oi.reindex(start_t, method="ffill").notna().to_numpy()
    fund = f.sort_index().reindex(close_t, method="ffill").to_numpy()
    ev = pd.DataFrame({"H": hh.to_numpy(), "L": ll.to_numpy(), "atr": atr_ref.to_numpy(), "close": h1["close"].to_numpy(),
                       "oi_drop": 1 - now / peak, "funding": fund}, index=close_t)
    ok = ((ev["H"] - ev["close"] >= FLUSH_ATR * ev["atr"]) & (ev["oi_drop"] >= OI_DROP) & (ev["funding"] <= FUND_MAX)
          & oi_ok_cov)
    return ev[ok]


@dataclass
class Trade:
    entry_t: pd.Timestamp
    entry: float
    qty: float
    sl: float
    tp1: float
    tp2: float
    half_done: bool = False
    pnl: float = 0.0
    funding: float = 0.0
    fees: float = 0.0


def run_flush(m15: pd.DataFrame, ev: pd.DataFrame, f: pd.Series, start: str, end: str, full_notional: bool):
    m = m15.loc[(m15.index >= pd.Timestamp(start, tz="UTC")) & (m15.index < pd.Timestamp(end, tz="UTC"))]
    o, h, lo, c = (m[k].to_numpy() for k in ("open", "high", "low", "close"))
    t_open = m.index
    t_close = t_open + pd.Timedelta(minutes=15)
    ev_at = {t: row for t, row in ev.iterrows()}
    fund = f.sort_index()
    fund = fund[(fund.index >= t_open[0]) & (fund.index < t_close[-1])]
    fund_by_bar = pd.Series(fund.to_numpy(), index=fund.index).groupby(
        np.searchsorted(t_close.to_numpy(), fund.index.to_numpy(), side="left")).sum().to_dict()

    cash, peak, killed = 10_000.0, 10_000.0, False
    day, day_start, day_block = None, cash, False
    armed: dict | None = None
    tr: Trade | None = None
    pending: dict | None = None
    trades, marks = [], []

    def fill(px_level: float, qty: float, why: str):
        nonlocal cash
        px = px_level * (1 - SLIP)
        fee = px * qty * TAKER
        pnl = (px - tr.entry) * qty
        cash += pnl - fee
        tr.pnl += pnl
        tr.fees += fee
        tr.qty -= qty
        if tr.qty <= 1e-12:
            trades.append({"entry_t": tr.entry_t, "exit_t": t_close[j], "why": why, "pnl": tr.pnl - tr.fees + tr.funding,
                           "fees": tr.fees, "funding": tr.funding, "r_mult": (tr.pnl - tr.fees + tr.funding) / risk_amt})

    risk_amt = 1.0
    for j in range(len(m)):
        d = t_open[j].normalize()
        if d != day:
            day, day_start, day_block = d, cash, False
        # entry decided at the previous bar's close
        if pending is not None and tr is None:
            entry = o[j] * (1 + SLIP)
            sl, tp1, tp2 = pending["sl"], pending["tp1"], pending["tp2"]
            if sl < entry < tp1:
                qty = cash / entry if full_notional else min(RISK * cash / (entry - sl), cash / entry)
                fee = entry * qty * TAKER
                cash -= fee
                risk_amt = qty * (entry - sl)
                tr = Trade(t_open[j], entry, qty, sl, tp1, tp2, fees=fee)
            pending = None
        if tr is not None:
            if j in fund_by_bar:
                amt = -tr.qty * c[j] * fund_by_bar[j]
                cash += amt
                tr.funding += amt
            if lo[j] <= tr.sl:
                fill(min(o[j], tr.sl), tr.qty, "SL")
            else:
                if not tr.half_done and h[j] >= tr.tp1:
                    tr.half_done = True
                    fill(max(o[j], tr.tp1), tr.qty / 2, "TP1")
                if tr.qty > 1e-12 and h[j] >= tr.tp2:
                    fill(max(o[j], tr.tp2), tr.qty, "TP2")
                if tr.qty > 1e-12 and t_close[j] - tr.entry_t >= pd.Timedelta(hours=TIME_STOP_H):
                    fill(c[j], tr.qty, "TIME")
            if tr.qty <= 1e-12:
                tr = None
        eq = cash + (tr.qty * (c[j] - tr.entry) if tr is not None else 0.0)
        peak = max(peak, eq)
        if eq <= (1 - KILL) * peak:
            killed = True
        if cash <= day_start * (1 - DAILY_CAP):
            day_block = True
        marks.append(eq)
        if tr is not None or killed:
            armed = None
            continue
        # arm / trigger
        if armed is not None:
            armed["L"] = min(armed["L"], lo[j])
            if c[j] > h[j - 1] and not day_block:
                L, H, a = armed["L"], armed["H"], armed["atr"]
                pending = {"sl": L - SL_ATR * a, "tp1": L + TP1 * (H - L), "tp2": L + TP2 * (H - L)}
                armed = None
            elif t_close[j] >= armed["until"]:
                armed = None
        if armed is None and pending is None and t_close[j] in ev_at:
            e = ev_at[t_close[j]]
            armed = {"H": e["H"], "L": e["L"], "atr": e["atr"], "until": t_close[j] + pd.Timedelta(hours=ARM_H)}
    eq = pd.Series(marks, index=t_close)
    daily = eq.groupby(eq.index.tz_localize(None).normalize()).last()
    daily = pd.concat([pd.Series([10_000.0], index=[daily.index[0] - pd.Timedelta(days=1)]), daily])
    return daily, pd.DataFrame(trades), killed


def trade_summary(t: pd.DataFrame) -> dict:
    if t.empty:
        return {"trades": 0}
    g, ls = t.loc[t.pnl > 0, "pnl"].sum(), -t.loc[t.pnl < 0, "pnl"].sum()
    return {"trades": int(len(t)), "win_rate": float((t.pnl > 0).mean()), "profit_factor": float(g / ls) if ls else float("inf"),
            "avg_r": float(t.r_mult.mean()), "exits": t.why.value_counts().to_dict(), "fees": float(t.fees.sum()),
            "funding": float(t.funding.sum())}


# ---------------------------------------------------------------- part 2

def how_positions(s: pd.DataFrame, start: str, end: str, round_trip: float) -> tuple[pd.Series, list[dict]]:
    r = (s["close"] / s["open"] - 1)
    slot = pd.Series(s.index.dayofweek * 24 + s.index.hour, index=s.index)
    dclose = s["close"].groupby(s.index.normalize()).last().dropna()
    ema = dclose.ewm(span=200, adjust=False).mean()
    below = (dclose < ema).shift(1)            # previous day's close vs EMA200
    weeks = pd.date_range(pd.Timestamp(start).normalize() - pd.Timedelta(days=7), end, freq="W-SUN")
    pos = pd.Series(0.0, index=s.index)
    log = []
    for ws in weeks:
        we = ws + pd.Timedelta(days=7)
        lb = r.loc[(r.index >= ws - pd.Timedelta(weeks=LOOKBACK_W)) & (r.index < ws)].dropna()
        g = lb.groupby(slot.reindex(lb.index))
        st = pd.DataFrame({"mean": g.mean(), "std": g.std(), "n": g.count(), "win": g.apply(lambda x: (x > 0).mean())})
        st["t"] = st["mean"] / (st["std"] / np.sqrt(st["n"]))
        sel = set(st.index[(st["t"] > T_MIN) & (st["win"] > WIN_MIN)])
        order = [(6 * 24 + k) % 168 for k in range(168)]          # Sunday 00:00 first
        hours = pd.date_range(ws, we, freq="1h", inclusive="left")
        keep = np.zeros(168, dtype=bool)
        k = 0
        blocks = 0
        while k < 168:
            if order[k] in sel:
                b = k
                while b < 168 and order[b] in sel:
                    b += 1
                exp = sum(st.loc[order[x], "mean"] for x in range(k, b))
                if exp > 2 * round_trip:
                    keep[k:b] = True
                    blocks += 1
                k = b
            else:
                k += 1
        idx = hours[(hours >= s.index[0]) & (hours <= s.index[-1])]
        size = below.reindex(idx.normalize()).fillna(False).map({True: 0.5, False: 1.0}).to_numpy()
        pos.loc[idx] = keep[[hours.get_loc(x) for x in idx]] * size
        log.append({"week": str(ws.date()), "selected": len(sel), "kept_hours": int(keep.sum()), "blocks": blocks})
    return pos, log


def run_how(s: pd.DataFrame, start: str, end: str, costs: RegimeCosts) -> tuple[pd.Series, dict]:
    rt = 2 * (costs.fee + costs.slip_bps / 1e4)
    pos, log = how_positions(s, start, end, rt)
    w = pos.shift(-1).fillna(0.0)
    eq, trades = simulate_weights(s, w, pd.Timestamp(start), pd.Timestamp(end), equity=10_000.0, costs=costs)
    daily = eq.groupby(eq.index.normalize()).last()
    inside = pos.loc[start:end]
    return daily, {"trades": int(len(trades)), "hours_held": int((inside > 0).sum()), "hours": int(len(inside)),
                   "weeks_with_any": int(sum(x["kept_hours"] > 0 for x in log)), "weeks": len(log),
                   "avg_selected_slots": float(np.mean([x["selected"] for x in log]))}


# ---------------------------------------------------------------- main

def corr(a: pd.Series, b: pd.Series) -> float:
    x = pd.concat([np.log(a).diff(), np.log(b).diff()], axis=1).dropna()
    return float(x.corr().iloc[0, 1]) if len(x) > 2 else float("nan")


def main() -> None:
    np.seterr(all="ignore")
    OUT.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    rep: dict = {"plan": "docs/research/r30-flush-and-hour-of-week-plan.md", "commit": commit}

    bench = {}
    for w in ("dev", "c1"):
        e = pd.read_csv(R15 / w / "equity.csv", index_col=0, parse_dates=True)
        bench[w] = {"R10a": e["R10a"], "3a": pd.read_csv(R20 / w / "equity_s1.0.csv", index_col=0, parse_dates=True).iloc[:, 0],
                    "BTC B&H": e["buy_and_hold"]}
    bench["c1_part"] = {k: v.loc["2020-09-14":] for k, v in bench["c1"].items()}
    rep["benchmarks"] = {w: {k: stats(v) for k, v in b.items()} for w, b in bench.items()}

    # part 1
    h1, m15, f, cov = perp()
    oi, oi_info = open_interest()
    ev = flush_events(h1, oi, f)
    rep["part1_data"] = {**cov, "oi": oi_info, "flush_events": int(len(ev))}
    ev.to_csv(OUT / "flush_events.csv")
    p1 = {}
    for w, (s, e) in P1_WIN.items():
        r = {}
        for full in (False, True):
            name = "full 1x notional (info)" if full else "1% risk (primary)"
            daily, t, killed = run_flush(m15, ev, f, s, e, full)
            r[name] = {**stats(daily), **trade_summary(t), "killed": killed, "corr_R10a": corr(daily, bench[w]["R10a"])}
            t.to_csv(OUT / f"trades_flush_{w}_{'full' if full else 'risk'}.csv", index=False)
            daily.to_csv(OUT / f"equity_flush_{w}_{'full' if full else 'risk'}.csv")
        p1[w] = r
    pr, pc = p1["dev"]["1% risk (primary)"], p1["c1_part"]["1% risk (primary)"]
    rep["part1"] = p1
    rep["part1_pass"] = bool(pr["trades"] >= 20 and pr.get("profit_factor", 0) >= 1.3 and pr["net"] > 0
                             and pc["net"] > 0 and pc.get("profit_factor", 0) >= 1.0)

    # part 2
    s1 = spot_1h()
    p2 = {}
    for w, (s, e) in P2_WIN.items():
        r = {}
        for name, costs in (("costs", SPOT_COSTS), ("zero cost (info)", RegimeCosts(fee=0.0, slip_bps=0.0))):
            daily, info = run_how(s1, s, e, costs)
            r[name] = {**stats(daily), **info, "corr_R10a": corr(daily, bench[w]["R10a"])}
            daily.to_csv(OUT / f"equity_how_{w}_{'cost' if name == 'costs' else 'zero'}.csv")
        p2[w] = r
    rep["part2"] = p2
    rep["part2_pass"] = bool(p2["dev"]["costs"]["net"] > 0 and p2["dev"]["costs"]["sharpe"] >= 0.5 and p2["c1"]["costs"]["net"] > 0)
    (OUT / "report.json").write_text(json.dumps(jsonable(rep), indent=2))

    def line(k, v):
        extra = {x: v[x] for x in ("trades", "win_rate", "profit_factor", "avg_r", "exits", "hours_held", "weeks_with_any",
                                   "avg_selected_slots", "corr_R10a", "killed") if x in v}
        print(f"  {k:26s} net {v['net']:+7.1%} {v['annual']:+6.1%}/yr dd {v['max_dd']:.1%} sh {v['sharpe']:.2f} {extra}")

    for w, b in rep["benchmarks"].items():
        print("bench", w)
        for k, v in b.items():
            line(k, v)
    print("events", len(ev), oi_info)
    for part in ("part1", "part2"):
        for w, r in rep[part].items():
            print(part, w)
            for k, v in r.items():
                line(k, v)
    print("part1_pass", rep["part1_pass"], "part2_pass", rep["part2_pass"])


if __name__ == "__main__":
    main()
