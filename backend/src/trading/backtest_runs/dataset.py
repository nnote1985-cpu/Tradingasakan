"""BTCUSDT spot 1h bars for backtest runs, from data.binance.vision monthly archives.

Each month's zip is checked against its published sha256 ``.CHECKSUM`` and kept in a
local cache, so a rerun reads the same bytes and the run records which files it used.
Bars are never read from Supabase (egress) and never from the C2 hold-out: no month
from ``C2_FIRST_MONTH`` on is ever requested.
"""

from __future__ import annotations

import hashlib
import io
import os
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from trading.market_data.binance_public import _get, parse_klines_csv

DATASET_ID = "binance-spot-btcusdt-1h-v1"
SPOT_BASE = "https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1h"
FIRST_BAR = pd.Timestamp("2017-08-17 04:00", tz="UTC")     # first hour in the archive
# Confirmation set C2 (2026-01 → 2026-10) is reserved; backtests from the web must end before it.
# Data after C2 is also refused: a run there would need C2 bars for indicator warm-up.
C2_START = pd.Timestamp("2026-01-01", tz="UTC")
LATEST_END = C2_START
MAX_GAP_HOURS = 48          # a longer hole in the measured window stops the run


class DatasetError(ValueError):
    """The requested bars cannot be provided; the message says why."""


Fetcher = Callable[[str], bytes | None]


def default_cache_dir() -> Path:
    return Path(os.environ.get("BACKTEST_DATA_DIR") or Path.home() / ".cache" / "tradingasakan" / "klines")


def _verified_download(url: str, fetch: Fetcher) -> bytes | None:
    blob = fetch(url)
    if blob is None:
        return None
    ref = fetch(url + ".CHECKSUM")
    if ref is None:
        raise DatasetError(f"ไฟล์ {url.rsplit('/', 1)[1]} ไม่มี checksum ให้ตรวจ")
    if hashlib.sha256(blob).hexdigest() != ref.decode().split()[0].lower():
        raise DatasetError(f"checksum ของไฟล์ {url.rsplit('/', 1)[1]} ไม่ตรง")
    return blob


@dataclass
class MonthCache:
    """Verified monthly zips on disk. A cached file is trusted only if its sha256 matches the
    one recorded next to it when it was downloaded."""
    directory: Path
    fetch: Fetcher = _get

    def month(self, y: int, m: int) -> tuple[bytes, str]:
        if (y, m) >= (C2_START.year, C2_START.month):
            raise DatasetError("ข้อมูลตั้งแต่ 2026-01 เป็นช่วง C2 ที่กันไว้ ระบบไม่โหลด")
        name = f"BTCUSDT-1h-{y}-{m:02d}.zip"
        path, sha_path = self.directory / name, self.directory / (name + ".sha256")
        if path.exists() and sha_path.exists():
            blob = path.read_bytes()
            sha = hashlib.sha256(blob).hexdigest()
            if sha == sha_path.read_text().strip():
                return blob, sha
        blob_or_none = _verified_download(f"{SPOT_BASE}/{name}", self.fetch)
        if blob_or_none is None:
            raise DatasetError(f"Binance ยังไม่มีไฟล์ข้อมูลเดือน {y}-{m:02d}")
        sha = hashlib.sha256(blob_or_none).hexdigest()
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        tmp.write_bytes(blob_or_none)
        tmp.replace(path)
        sha_path.write_text(sha)
        return blob_or_none, sha


def _months(start: pd.Timestamp, end_exclusive: pd.Timestamp) -> list[tuple[int, int]]:
    last = end_exclusive - pd.Timedelta(hours=1)
    out, y, m = [], start.year, start.month
    while (y, m) <= (last.year, last.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def gaps(h1: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> list[dict[str, object]]:
    """Missing hours in [start, end) as runs: first missing hour (UTC) and count."""
    grid = pd.date_range(start.tz_convert("UTC"), end.tz_convert("UTC"), freq="1h", inclusive="left")
    missing = grid.difference(pd.DatetimeIndex(h1.index))
    out: list[dict[str, object]] = []
    for t in missing:
        if out and pd.Timestamp(str(out[-1]["from"])) + pd.Timedelta(hours=int(str(out[-1]["hours"]))) == t:
            out[-1]["hours"] = int(str(out[-1]["hours"])) + 1
        else:
            out.append({"from": t.isoformat(), "hours": 1})
    return out


@dataclass(frozen=True)
class LoadedBars:
    h1: pd.DataFrame                    # index open_time (UTC); open/high/low/close/volume
    files: list[dict[str, str]]         # {"month": "2024-01", "sha256": ...}
    dataset_hash: str                   # sha256 over the month list and file hashes
    gaps: list[dict[str, object]]       # missing hours inside [load_start, end)


def load_h1(load_start: pd.Timestamp, end: pd.Timestamp, cache: MonthCache) -> LoadedBars:
    """Bars with open time in [load_start, end). Refuses C2, ranges before the archive, missing
    months, and holes longer than ``MAX_GAP_HOURS``."""
    if end > LATEST_END:
        raise DatasetError("วันสิ้นสุดต้องไม่เกิน 2026-01-01 00:00 UTC เพราะปี 2026 เป็นช่วง C2 ที่กันไว้")
    if load_start < FIRST_BAR.floor("1D"):
        raise DatasetError(f"ข้อมูลเริ่มที่ {FIRST_BAR:%Y-%m-%d} แต่งานนี้ต้องใช้ข้อมูลตั้งแต่ {load_start:%Y-%m-%d}")
    frames, files = [], []
    for y, m in _months(load_start, end):
        blob, sha = cache.month(y, m)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            frames.append(parse_klines_csv(z.read(z.namelist()[0])))
        files.append({"month": f"{y}-{m:02d}", "sha256": sha})
    df = pd.concat(frames).sort_index()
    df = df[~df.index.duplicated(keep="first")]
    df = df[(df.index >= load_start) & (df.index < end)]
    holes = gaps(df, max(load_start, FIRST_BAR), end)
    worst = max((int(str(g["hours"])) for g in holes), default=0)
    if worst > MAX_GAP_HOURS:
        g = max(holes, key=lambda g: int(str(g["hours"])))
        raise DatasetError(f"ข้อมูลขาด {g['hours']} hours ตั้งแต่ {g['from']} (ยอมให้ขาดได้ไม่เกิน {MAX_GAP_HOURS} ชั่วโมง)")
    digest = hashlib.sha256((DATASET_ID + "".join(f"{f['month']}:{f['sha256']}" for f in files)).encode()).hexdigest()
    return LoadedBars(df, files, digest, holes)
