"""Paper runner: steps every running paper book once per closed 1h bar.

Its own process (``python -m trading.paper_runs.runner``, systemd ``tradingasakan-paper`` on the
VM), never a trading worker: no exchange keys, public market data only, and it writes only the
``trading.paper_*`` tables. Each minute it checks whether a new 1h bar has closed; if so it fetches
the closed bars, stores the ones it has not seen (first seen wins), and steps each book with the
backtest's own ``simulate``. Events and daily marks are inserted with ``on conflict do nothing``,
so a restart in the middle of a step duplicates nothing. A changed past or a cash/BTC mismatch
stops the book as ``diverged`` with both versions kept in ``stop_reason``.

Egress: bars and recorded events are read once at start and kept in memory; afterwards the runner
reads only the list of running book ids (every 5 minutes) and writes a few rows an hour.
"""

from __future__ import annotations

import json
import signal
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
from psycopg.types.json import Jsonb

from trading.backtest_runs.spec import RunSpec
from trading.paper_runs import book, compare, live

BOOKS_EVERY_S = 300.0
POLL_S = 60.0
COMPARE_EVERY_S = 3600.0    # archive days appear the next day; try at most hourly
COMPARE_DAYS_PER_CYCLE = 3
NUM = ("open", "high", "low", "close", "volume")


def content(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


@dataclass
class Book:
    paper_id: str
    spec: RunSpec
    last_end: pd.Timestamp | None
    events: dict[str, str] = field(default_factory=dict)
    marks: dict[str, dict[str, Any]] = field(default_factory=dict)
    compared: set[str] = field(default_factory=set)


class Store:
    """The runner's SQL. ``conn`` is a psycopg connection in autocommit mode."""

    def __init__(self, conn: Any) -> None:
        self.conn = conn

    def running_ids(self) -> set[str]:
        return {str(r[0]) for r in self.conn.execute("select paper_id from trading.paper_runs where status = 'running'").fetchall()}

    def load_book(self, paper_id: str) -> Book:
        spec_json, spec_hash, last_end = self.conn.execute(
            "select spec, spec_hash, last_end from trading.paper_runs where paper_id = %s", (paper_id,)).fetchone()
        spec = RunSpec.model_validate(spec_json)
        if spec.digest() != spec_hash:
            raise book.Diverged("spec ที่เก็บไว้ไม่ตรงกับ hash")
        b = Book(paper_id, spec, pd.Timestamp(last_end).tz_convert("UTC") if last_end else None)
        for key, payload in self.conn.execute("select key, payload from trading.paper_events where paper_id = %s", (paper_id,)):
            b.events[key] = content(payload)
        for row in self.conn.execute("select day, cash, qty, close, equity, bh from trading.paper_daily where paper_id = %s",
                                     (paper_id,)):
            b.marks[row[0].isoformat()] = {"day": row[0].isoformat(), "cash": row[1], "qty": row[2], "close": row[3],
                                           "equity": row[4], "bh": row[5]}
        for (day,) in self.conn.execute("select day from trading.paper_compare_days where paper_id = %s", (paper_id,)):
            b.compared.add(day.isoformat())
        return b

    def add_compare(self, paper_id: str, day: str, report: dict[str, Any]) -> None:
        self.conn.execute("insert into trading.paper_compare_days (paper_id, day, report) values (%s, %s, %s) "
                          "on conflict (paper_id, day) do nothing", (paper_id, day, Jsonb(report)))

    def bars(self, since: pd.Timestamp) -> pd.DataFrame:
        rows = self.conn.execute("select open_time, open, high, low, close, volume, seen_at from trading.paper_bars "
                                 "where open_time >= %s order by open_time", (since.to_pydatetime(),)).fetchall()
        df = pd.DataFrame(rows, columns=["open_time", *NUM, "seen_at"])
        df["open_time"] = pd.to_datetime(df["open_time"], utc=True)
        df["seen_at"] = pd.to_datetime(df["seen_at"], utc=True)
        df = df.set_index("open_time")
        return df[list(NUM)].astype(float).assign(seen_at=df["seen_at"])

    def add_bars(self, df: pd.DataFrame, seen_at: pd.Timestamp) -> None:
        if df.empty:
            return
        with self.conn.cursor() as cur:
            cur.executemany("insert into trading.paper_bars (open_time, open, high, low, close, volume, seen_at) "
                            "values (%s, %s, %s, %s, %s, %s, %s) "
                            "on conflict (open_time) do nothing",
                            [(pd.Timestamp(t).to_pydatetime(), *(float(v) for v in row), seen_at.to_pydatetime())
                             for t, row in zip(df.index, df[list(NUM)].itertuples(index=False), strict=True)])

    def save(self, b: Book, s: book.Step, new: list[book.Event], new_marks: list[dict[str, Any]]) -> None:
        with self.conn.transaction():
            with self.conn.cursor() as cur:
                if new:
                    cur.executemany("insert into trading.paper_events (paper_id, key, kind, at, payload) values (%s, %s, %s, %s, %s) "
                                    "on conflict (paper_id, key) do nothing",
                                    [(b.paper_id, e.key, e.kind, pd.Timestamp(e.at).to_pydatetime(), Jsonb(e.payload)) for e in new])
                if new_marks:
                    cur.executemany("insert into trading.paper_daily (paper_id, day, cash, qty, close, equity, bh) "
                                    "values (%s, %s, %s, %s, %s, %s, %s) on conflict (paper_id, day) do nothing",
                                    [(b.paper_id, m["day"], m["cash"], m["qty"], m["close"], m["equity"], m["bh"]) for m in new_marks])
            self.conn.execute("update trading.paper_runs set last_end = %s, last_step_at = now(), last_error = null, state = %s, "
                              "summary = %s where paper_id = %s and status = 'running'",
                              (s.end.to_pydatetime(), Jsonb(s.state), Jsonb(s.summary), b.paper_id))

    def error(self, paper_id: str, message: str) -> None:
        self.conn.execute("update trading.paper_runs set last_error = %s, last_step_at = now() where paper_id = %s and status = 'running'",
                          (message[:2000], paper_id))

    def diverge(self, paper_id: str, reason: str) -> None:
        self.conn.execute("update trading.paper_runs set status = 'diverged', stopped_at = now(), stop_reason = %s "
                          "where paper_id = %s and status = 'running'", (reason[:4000], paper_id))


class Runner:
    def __init__(self, store: Store, fetch: live.Fetcher | None = None, log: Callable[[str], None] = print,
                 archive: compare.DayArchive | None = None) -> None:
        self.store = store
        self.fetch = fetch
        self.log = log
        self.archive = archive or compare.DayArchive(compare.default_archive_dir())
        self.books: dict[str, Book] = {}
        self.bars = pd.DataFrame(columns=list(NUM), index=pd.DatetimeIndex([], tz="UTC", name="open_time"))
        self.seen_at = pd.Series(index=pd.DatetimeIndex([], tz="UTC"), dtype="datetime64[ns, UTC]")
        self.books_checked = -1e18
        self.compare_tried = -1e18

    def refresh_books(self, clock: float) -> None:
        ids = self.store.running_ids()
        for gone in set(self.books) - ids:
            del self.books[gone]
        for pid in ids - set(self.books):
            try:
                self.books[pid] = self.store.load_book(pid)
            except book.Diverged as e:
                self.store.diverge(pid, str(e))
        self.books_checked = clock

    def _need_from(self) -> pd.Timestamp | None:
        starts = [pd.Timestamp(b.spec.load_start_utc).tz_convert("UTC") for b in self.books.values()]
        return min(starts) if starts else None

    def sync_bars(self, now: pd.Timestamp) -> None:
        """Have every closed bar from the earliest warm-up start to ``now``: database first, then
        REST for what is missing. A bar already stored is never replaced."""
        need = self._need_from()
        if need is None:
            return
        if self.bars.empty or self.bars.index[0] > need:
            loaded = self.store.bars(need)
            self.seen_at = loaded["seen_at"]
            self.bars = loaded[list(NUM)]
        last_closed_open = now.floor("1h") - pd.Timedelta(hours=1)
        have_to = self.bars.index[-1] if not self.bars.empty else None
        ranges = []
        if self.bars.empty or self.bars.index[0] > need:
            ranges.append(need)
        if have_to is not None and have_to < last_closed_open:
            ranges.append(have_to + pd.Timedelta(hours=1))
        for since in sorted(set(ranges)):
            got = live.fetch_closed(since, now, self.fetch) if self.fetch else live.fetch_closed(since, now)
            got = got[~got.index.isin(self.bars.index)]
            if got.empty:
                continue
            self.store.add_bars(got, now)
            self.bars = pd.concat([self.bars, got[list(NUM)]]).sort_index()
            self.seen_at = pd.concat([self.seen_at, pd.Series(now, index=got.index)]).sort_index()

    def step_book(self, b: Book, end: pd.Timestamp) -> None:
        if b.last_end is not None and b.last_end >= end:
            return
        try:
            s = book.step(b.spec, self.bars, end)
            if s is None:
                return
            new, changed = book.compare(b.events, s.events)
            bad_marks = [m for m in s.marks if m["day"] in b.marks and b.marks[m["day"]] != m]
            if changed or bad_marks:
                raise book.Diverged(json.dumps({"events": changed[:20], "marks": bad_marks[:5]}, ensure_ascii=False))
        except book.Diverged as e:
            self.log(f"paper {b.paper_id}: diverged: {e}")
            self.store.diverge(b.paper_id, str(e))
            self.books.pop(b.paper_id, None)
            return
        except book.BookError as e:
            self.store.error(b.paper_id, str(e))
            return
        new_marks = [m for m in s.marks if m["day"] not in b.marks]
        self.store.save(b, s, new, new_marks)
        b.events.update({e.key: e.content() for e in new})
        b.marks.update({m["day"]: m for m in new_marks})
        b.last_end = s.end

    def cycle(self, now: pd.Timestamp, clock: float) -> None:
        end = now.floor("1h")
        due = any(b.last_end is None or b.last_end < end for b in self.books.values())
        if clock - self.books_checked >= BOOKS_EVERY_S or due:
            self.refresh_books(clock)
        if not self.books:
            return
        try:
            self.sync_bars(now)
        except live.LiveDataError as e:
            for b in self.books.values():
                self.store.error(b.paper_id, str(e))
            return
        if self.bars.empty:
            return
        # Step only to the close of the newest stored bar: a bar Binance has not published yet
        # must not be treated as missing, or the past would change when it arrives.
        end = min(end, self.bars.index[-1] + pd.Timedelta(hours=1))
        for b in list(self.books.values()):
            self.step_book(b, end)
        if clock - self.compare_tried >= COMPARE_EVERY_S:
            self.compare_tried = clock
            for b in list(self.books.values()):
                self.compare_book(b, end)

    def compare_book(self, b: Book, end: pd.Timestamp) -> None:
        """Replay finished days on the archive, oldest first, a few per cycle."""
        start = pd.Timestamp(b.spec.start_utc).tz_convert("UTC")
        last_day = (min(end, b.last_end) if b.last_end is not None else start).floor("1D")
        days = [d for d in pd.date_range(start, last_day, freq="1D", inclusive="left") if f"{d:%Y-%m-%d}" not in b.compared]
        for d in days[:COMPARE_DAYS_PER_CYCLE]:
            try:
                frames = []
                for a in pd.date_range(start, d, freq="1D"):
                    got = self.archive.day(a)
                    if got is None:
                        return                      # not published yet; next hour
                    frames.append(got)
                rep = compare.report(b.spec, self.bars, self.seen_at, pd.concat(frames).sort_index(), d)
            except (compare.ArchiveError, book.BookError) as e:
                self.log(f"paper {b.paper_id}: compare {d:%Y-%m-%d}: {e}")
                return
            self.store.add_compare(b.paper_id, rep["day"], rep)
            b.compared.add(rep["day"])


def serve(connect: Callable[[], Any], stop: Callable[[], bool], sleep: Callable[[float], None] = time.sleep,
          now: Callable[[], pd.Timestamp] = lambda: pd.Timestamp.now(tz="UTC"), clock: Callable[[], float] = time.monotonic,
          log: Callable[[str], None] = print) -> None:
    runner: Runner | None = None
    while not stop():
        try:
            if runner is None:
                runner = Runner(Store(connect()), log=log)
            runner.cycle(now(), clock())
        except Exception as e:  # noqa: BLE001  (database or network hiccup: start fresh next round)
            log(f"paper runner: {type(e).__name__}: {e}")
            if runner is not None:
                try:
                    runner.store.conn.close()
                except Exception:  # noqa: BLE001, S110
                    pass
            runner = None
        sleep(POLL_S)


def main() -> int:
    import psycopg

    from trading.config import load_settings

    settings = load_settings()
    if not settings.database_url:
        print("paper runner: DATABASE_URL is required", file=sys.stderr)
        return 2
    url = settings.database_url
    stopping: list[int] = []
    signal.signal(signal.SIGINT, lambda s, _f: stopping.append(s))
    signal.signal(signal.SIGTERM, lambda s, _f: stopping.append(s))

    def sleep(seconds: float) -> None:
        end = time.monotonic() + seconds
        while not stopping and time.monotonic() < end:
            time.sleep(0.2)

    print("paper runner started", flush=True)
    serve(lambda: psycopg.connect(url, autocommit=True, connect_timeout=10, prepare_threshold=None),
          lambda: bool(stopping), sleep=sleep, log=lambda m: print(m, flush=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
