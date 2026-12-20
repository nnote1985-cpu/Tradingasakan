"""Closed BTCUSDT spot 1h bars from Binance's public market-data REST (no key).

Only bars whose close time has passed are returned, so a bar still forming is never used.
"""

from __future__ import annotations

import json
from collections.abc import Callable

import pandas as pd

from trading.market_data.binance_public import _get

LIVE_DATASET_ID = "binance-spot-btcusdt-1h-live-v1"
KLINES_URL = "https://data-api.binance.vision/api/v3/klines"
PAGE = 1000

Fetcher = Callable[[str], bytes | None]


class LiveDataError(RuntimeError):
    """Bars could not be fetched; the message is shown on the book."""


def _parse(rows: list[list[object]]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"], index=pd.DatetimeIndex([], tz="UTC", name="open_time"))
    df = pd.DataFrame([r[:6] for r in rows], columns=["open_time", "open", "high", "low", "close", "volume"])
    df["open_time"] = pd.to_datetime(pd.to_numeric(df["open_time"]), unit="ms", utc=True)
    return df.set_index("open_time").astype(float)


def fetch_closed(since: pd.Timestamp, now: pd.Timestamp, fetch: Fetcher = _get) -> pd.DataFrame:
    """Bars with open time >= ``since`` that closed by ``now`` (open time + 1h <= now)."""
    since, now = since.tz_convert("UTC"), now.tz_convert("UTC")
    last_open = now.floor("1h") - pd.Timedelta(hours=1)
    frames, cursor = [], since
    while cursor <= last_open:
        url = f"{KLINES_URL}?symbol=BTCUSDT&interval=1h&startTime={int(cursor.timestamp() * 1000)}&limit={PAGE}"
        raw = fetch(url)
        if raw is None:
            raise LiveDataError("Binance ไม่ตอบข้อมูลแท่งราคา")
        rows = json.loads(raw)
        page = _parse(rows)
        page = page[page.index <= last_open]
        if page.empty:
            break
        frames.append(page)
        if len(rows) < PAGE:
            break
        cursor = page.index[-1] + pd.Timedelta(hours=1)
    if not frames:
        return _parse([])
    df = pd.concat(frames).sort_index()
    return df[~df.index.duplicated(keep="first")]
