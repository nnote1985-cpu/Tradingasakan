"""C2 confirmation of R10a and 3a, pre-declared in docs/research/c2-confirm-r10a-3a-plan.md (criteria approved by Note
2026-12-29). Run the c2 stage once, on or after 2027-01-11.

    PYTHONPATH=research/spike uv run python research/spike/run_c2.py check   # 2025 only (dev data), no 2026 file
    PYTHONPATH=research/spike uv run python research/spike/run_c2.py c2      # once, >= 2027-01-11
"""

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import run_r15
from common import jsonable
from run_r21 import stats

from trading.strategies.funding_overlay_v3 import simulate_weights
from trading.strategies.trend_regime_v2 import RegimeCosts

OUT = Path("/mnt/project-files/c2-results")
NOT_BEFORE = date(2027, 1, 11)
R20_DEV_3A = Path("/mnt/project-files/r20-results/dev/equity_s1.0.csv")
STAGES = {
    # check: dev data only; 2025 scored, warm-up from 2024-08, compared with the stored R20 dev curve
    "check": {"data": (date(2024, 8, 1), date(2025, 12, 31)), "dir": "data/c2check",
              "windows": {"2025": ("2025-01-01", "2026-01-01")}, "decide": None},
    "c2": {"data": (date(2025, 8, 1), date(2026, 12, 31)), "dir": "data/c2",
           "windows": {"C2": ("2026-01-01", "2026-10-01"), "C2-ext": ("2026-10-01", "2027-01-01"),
                       "2026 full": ("2026-01-01", "2027-01-01")}, "decide": "C2"},
}


def curves(daily, spot, fd, start, end, costs=None) -> dict[str, pd.Series]:
    costs = costs or run_r15.Costs()
    _, feats = run_r15.targets(daily, fd)
    w = feats["r10a_w"]
    r10a, _ = simulate_weights(daily, w, pd.Timestamp(start), pd.Timestamp(end), equity=10_000.0,
                               costs=RegimeCosts(fee=costs.spot_fee, slip_bps=costs.slip * 1e4))
    u = w.where(w.notna())
    a3 = run_r15.simulate(daily, spot, fd, u + 0.5 * (1 - u), -0.5 * (1 - u), start, end, costs)[0]
    return {"R10a": r10a, "3a": a3, "B&H": run_r15.buy_and_hold(spot, start, end, costs)}


def verdict(s: dict) -> dict:
    r, a, b = s["R10a"], s["3a"], s["B&H"]
    r_ok = bool(r["sharpe"] > b["sharpe"] and r["max_dd"] <= b["max_dd"])
    a_self = bool(a["sharpe"] > b["sharpe"] and a["max_dd"] <= b["max_dd"])
    a_ok = bool(a_self and a["sharpe"] >= r["sharpe"] and a["max_dd"] <= r["max_dd"] + 0.01)
    return {"R10a_pass": r_ok, "3a_pass": a_ok, "R10a_net_negative": r["net"] < 0, "3a_net_negative": a["net"] < 0}


def run_symbol(sym: str, st: dict) -> dict:
    run_r15.SYMBOL = sym
    a, b = st["data"]
    win = {"data": (a, b), "perp_dir": f"{st['dir']}/{sym}_um", "spot_dir": f"{st['dir']}/{sym}_spot"}
    daily, spot, fd, info = run_r15.market(win)
    out: dict = {"data": info, "windows": {}}
    for name, (s, e) in st["windows"].items():
        cs = curves(daily, spot, fd, s, e)
        cs2 = curves(daily, spot, fd, s, e, run_r15.Costs().x(2))
        out["windows"][name] = {k: stats(v) for k, v in cs.items()}
        out["windows"][name]["costs_x2"] = {k: stats(v) for k, v in cs2.items() if k != "B&H"}
        pd.DataFrame(cs).to_csv(OUT / f"equity_{sym}_{name.replace(' ', '_')}.csv")
        if name == st["decide"]:
            out["verdict"] = verdict(out["windows"][name])
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=list(STAGES))
    stage = ap.parse_args().stage
    np.seterr(all="ignore")
    global OUT
    if stage == "c2":
        if date.today() < NOT_BEFORE:
            raise SystemExit(f"C2 may not run before {NOT_BEFORE}")
        if (OUT / "report.json").exists():
            raise SystemExit("C2 was already run; see report.json (no re-runs)")
    else:
        OUT = OUT / "check"
    OUT.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    rep = {"plan": "docs/research/c2-confirm-r10a-3a-plan.md", "commit": commit, "stage": stage,
           "BTCUSDT": run_symbol("BTCUSDT", STAGES[stage])}
    if stage == "check":
        ref = pd.read_csv(R20_DEV_3A, index_col=0, parse_dates=True).iloc[:, 0]
        ref = ref[(ref.index >= "2024-12-31") & (ref.index < "2026-01-01")]
        rep["check_vs_r20_dev_2025"] = {"r20_dev_3a_net_2025": float(ref.iloc[-1] / ref.iloc[0] - 1),
                                        "this_3a_net_2025": rep["BTCUSDT"]["windows"]["2025"]["3a"]["net"]}
    else:
        rep["ETHUSDT (secondary, not deciding)"] = run_symbol("ETHUSDT", STAGES[stage])
    (OUT / "report.json").write_text(json.dumps(jsonable(rep), indent=2))
    for sym in [k for k in rep if k.startswith(("BTC", "ETH"))]:
        for w, v in rep[sym]["windows"].items():
            for k in ("R10a", "3a", "B&H"):
                x = v[k]
                print(f"{sym[:7]} {w:9s} {k:5s} net {x['net']:+7.1%} dd {x['max_dd']:.1%} sh {x['sharpe']:.2f}")
        print(sym[:7], rep[sym].get("verdict"))
    print(rep.get("check_vs_r20_dev_2025"))


if __name__ == "__main__":
    main()
