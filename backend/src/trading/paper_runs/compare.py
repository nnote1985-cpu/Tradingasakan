"""Paper vs replay: the same spec over Binance's verified daily archive for the book's days.

Warm-up bars are the ones the book saw, so the only input that differs is the price data of
the book's own days. Each finished day gets a small report: bars whose OHLC differ from what
the book saw, how late the book saw each bar, decisions and fills that differ, fees, and the
equity gap at the day's close. Days before 2026-11-01 are never requested (C2 guard).
"""

from __future__ import annotations

import hashlib
import io
import os
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from trading.backtest_runs.spec import RunSpec
from trading.market_data.binance_public import _get, parse_klines_csv
from trading.paper_runs import book
from trading.paper_runs.live import Fetcher

DAILY_BASE = "https://data.binance.vision/data/spot/daily/klines/BTCUSDT/1h"
FIRST_ARCHIVE_DAY = pd.Timestamp("2026-11-01", tz="UTC")   # nothing from C2 (2026-01 → 10)
LATE_AFTER = pd.Timedelta(minutes=5)


class ArchiveError(RuntimeError):
    pass


def default_archive_dir() -> Path:
    return Path(os.environ.get("PAPER_ARCHIVE_DIR") or Path.home() / ".cache" / "tradingasakan" / "paper-archive")


@dataclass
class DayArchive:
    """Verified daily 1h zips on disk; None while Binance has not published the day yet."""
    directory: Path
    fetch: Fetcher = _get

    def day(self, d: pd.Timestamp) -> pd.DataFrame | None:
        d = d.tz_convert("UTC").floor("1D")
        if d < FIRST_ARCHIVE_DAY:
            raise ArchiveError("ไม่โหลดข้อมูลก่อน 2026-11 (ช่วง C2 ที่กันไว้)")
        name = f"BTCUSDT-1h-{d:%Y-%m-%d}.zip"
        path = self.directory / name
        if path.exists():
            blob = path.read_bytes()
        else:
            got = self.fetch(f"{DAILY_BASE}/{name}")
            if got is None:
                return None
            ref = self.fetch(f"{DAILY_BASE}/{name}.CHECKSUM")
            if ref is None or hashlib.sha256(got).hexdigest() != ref.decode().split()[0].lower():
                raise ArchiveError(f"checksum ของไฟล์ {name} ไม่ตรงหรือไม่มี")
            self.directory.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            tmp.write_bytes(got)
            tmp.replace(path)
            blob = got
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            return parse_klines_csv(z.read(z.namelist()[0]))


def _r(x: float | None, nd: int = 6) -> float | None:
    return None if x is None else round(float(x), nd)


def report(spec: RunSpec, seen: pd.DataFrame, seen_at: pd.Series, archive: pd.DataFrame, day: pd.Timestamp) -> dict[str, Any]:
    """Compare the book (``seen`` bars) with a replay (warm-up from ``seen``, the book's days from
    ``archive``) for one finished UTC day."""
    start = pd.Timestamp(spec.start_utc).tz_convert("UTC")
    end = day + pd.Timedelta(days=1)
    replay_bars = pd.concat([seen[seen.index < start], archive[(archive.index >= start) & (archive.index < end)]]).sort_index()
    paper = book.step(spec, seen, end)
    replay = book.step(spec, replay_bars, end)
    if paper is None or replay is None:
        raise ArchiveError("ยังไม่มีข้อมูลพอเทียบ")
    hours = pd.date_range(day, end, freq="1h", inclusive="left")
    cols = ["open", "high", "low", "close"]
    a, s = archive.reindex(hours)[cols], seen.reindex(hours)[cols]
    diff = (s - a).abs()
    differ = diff.max(axis=1) > 1e-9
    lag = (seen_at.reindex(hours) - (hours + pd.Timedelta(hours=1)).to_series(index=hours))
    lag_s = lag.dt.total_seconds()
    in_day = [e for e in paper.events if day <= pd.Timestamp(e.at) < end]
    other = {e.key: e for e in replay.events if day <= pd.Timestamp(e.at) < end}
    mine = {e.key: e for e in in_day}
    changed = sorted(k for k in set(mine) | set(other) if k not in mine or k not in other or mine[k].content() != other[k].content())
    all_hours = pd.date_range(start, end, freq="1h", inclusive="left")
    diff_all = (seen.reindex(all_hours)[cols] - archive.reindex(all_hours)[cols]).abs().max(axis=1)
    differ_to_date = int((diff_all > 1e-9).sum() + (seen.reindex(all_hours)["close"].isna()
                                                    != archive.reindex(all_hours)["close"].isna()).sum())
    pm = next((m for m in paper.marks if m["day"] == f"{day:%Y-%m-%d}"), None)
    rm = next((m for m in replay.marks if m["day"] == f"{day:%Y-%m-%d}"), None)
    fees_p = sum(e.payload["fee"] for e in paper.events if e.kind in ("buy", "sell"))
    fees_r = sum(e.payload["fee"] for e in replay.events if e.kind in ("buy", "sell"))
    return {
        "day": f"{day:%Y-%m-%d}",
        "bars": {"hours": len(hours), "missing_in_paper": int(s["close"].isna().sum()), "missing_in_archive": int(a["close"].isna().sum()),
                 "differ": int(differ.sum()), "max_abs_diff": _r(diff.max().max() if differ.any() else 0.0)},
        "seen_lag_seconds": {"max": _r(lag_s.max(), 0), "mean": _r(lag_s.mean(), 0), "late": int((lag > LATE_AFTER).sum())},
        "events": {"paper": len(mine), "replay": len(other), "differ": changed[:20]},
        "equity": {"paper": _r(pm["equity"] if pm else None, 2), "replay": _r(rm["equity"] if rm else None, 2),
                   "gap": _r(pm["equity"] - rm["equity"], 2) if pm and rm else None},
        "cash_btc": {"paper": [_r(pm["cash"], 2), _r(pm["qty"], 8)] if pm else None,
                     "replay": [_r(rm["cash"], 2), _r(rm["qty"], 8)] if rm else None},
        "fees_to_date": {"paper": _r(fees_p, 2), "replay": _r(fees_r, 2)},
        "bars_differ_to_date": differ_to_date,
        "cause": cause(changed, pm, rm, differ_to_date),
    }


def cause(changed: list[str], pm: dict[str, Any] | None, rm: dict[str, Any] | None, differ_to_date: int) -> str:
    """identical: same events and equity. price_data: the book saw bars that differ from the
    archive (on this day or earlier). unexplained: same bars but different results (a bug)."""
    same_equity = pm is not None and rm is not None and abs(pm["equity"] - rm["equity"]) < 0.01
    if not changed and same_equity:
        return "identical"
    return "price_data" if differ_to_date else "unexplained"
