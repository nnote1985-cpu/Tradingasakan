"""Research worker: runs queued backtests from ``trading.backtest_runs``.

Its own process (``python -m trading.backtest_runs.worker``), never a trading worker: it has no
exchange credentials and touches no trading table. It claims one run at a time with a lease; a
run whose worker died (lease expired) is claimed again, up to 3 attempts. A run that cannot be
simulated (bad data, refused recipe) fails at once with its reason. The result is written in the
same update that marks the run succeeded, so a half report is never visible.

Polling is cheap on egress: every 3 s for 5 minutes after the last run, then every 30 s.
"""

from __future__ import annotations

import gzip
import json
import os
import platform
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

from trading.backtest_runs.dataset import DatasetError, MonthCache, default_cache_dir
from trading.backtest_runs.run import run
from trading.backtest_runs.spec import RunSpec, Unsupported

MAX_ATTEMPTS = 3
LEASE = "30 minutes"
BUSY_POLL_S, IDLE_POLL_S, BUSY_FOR_S = 3.0, 30.0, 300.0
ROOT = Path(__file__).resolve().parents[4]

GIVE_UP_SQL = f"""
update trading.backtest_runs set status = 'failed', finished_at = now(), lease_owner = null, lease_until = null,
       error = 'งานหยุดกลางทางครบ {MAX_ATTEMPTS} ครั้ง (worker ดับระหว่างรัน)'
 where status = 'running' and lease_until < now() and attempts >= {MAX_ATTEMPTS}
"""
CLAIM_SQL = f"""
update trading.backtest_runs set status = 'running', attempts = attempts + 1, lease_owner = %(owner)s,
       lease_until = now() + interval '{LEASE}', started_at = coalesce(started_at, now())
 where run_id = (select run_id from trading.backtest_runs
                  where (status = 'queued' or (status = 'running' and lease_until < now())) and attempts < {MAX_ATTEMPTS}
                  order by created_at for update skip locked limit 1)
returning run_id, spec, spec_hash
"""
SUCCEED_SQL = """
update trading.backtest_runs set status = 'succeeded', finished_at = now(), lease_owner = null, lease_until = null,
       git_commit = %(git)s, dataset_hash = %(dataset)s, result_checksum = %(checksum)s, summary = %(summary)s,
       result_gz = %(result)s
 where run_id = %(run_id)s and status = 'running' and lease_owner = %(owner)s
"""
FAIL_SQL = """
update trading.backtest_runs set status = 'failed', finished_at = now(), lease_owner = null, lease_until = null, error = %(error)s
 where run_id = %(run_id)s and status = 'running' and lease_owner = %(owner)s
"""


def compress(result: dict[str, Any]) -> bytes:
    return gzip.compress(json.dumps(result, separators=(",", ":"), allow_nan=False).encode(), compresslevel=9, mtime=0)


def git_commit() -> str | None:
    env = os.environ.get("GIT_COMMIT", "").strip().lower()
    if env:
        return env
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5, check=True)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def process_one(conn: Any, owner: str, cache: MonthCache, commit: str | None,
                runner: Callable[[RunSpec, MonthCache], dict[str, Any]] = run) -> bool:
    """Claim and run one backtest. Returns False when the queue is empty."""
    conn.execute(GIVE_UP_SQL)
    row = conn.execute(CLAIM_SQL, {"owner": owner}).fetchone()
    if row is None:
        return False
    run_id, spec_json, spec_hash = row
    try:
        spec = RunSpec.model_validate(spec_json)
        if spec.digest() != spec_hash:
            raise Unsupported("spec ที่เก็บไว้ไม่ตรงกับ hash")
        result = runner(spec, cache)
    except (Unsupported, DatasetError) as e:
        conn.execute(FAIL_SQL, {"run_id": run_id, "owner": owner, "error": str(e)[:2000]})
        return True
    except Exception as e:  # noqa: BLE001  (any engine error ends this run, not the worker)
        conn.execute(FAIL_SQL, {"run_id": run_id, "owner": owner, "error": f"{type(e).__name__}: {e}"[:2000]})
        return True
    conn.execute(SUCCEED_SQL, {"run_id": run_id, "owner": owner, "git": commit, "dataset": result["data"]["dataset_hash"],
                               "checksum": result["checksum"], "summary": Jsonb(result["summary"]), "result": compress(result)})
    return True


def serve(connect: Callable[[], Any], owner: str, cache: MonthCache, stop: Callable[[], bool],
          sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
          log: Callable[[str], None] = print) -> None:
    commit = git_commit()
    last_job = -BUSY_FOR_S
    conn = None
    while not stop():
        try:
            if conn is None:
                conn = connect()
            if process_one(conn, owner, cache, commit):
                last_job = clock()
                continue
        except Exception as e:  # noqa: BLE001  (database hiccup: reconnect on the next round)
            log(f"backtest worker: {type(e).__name__}: {e}")
            if conn is not None:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001, S110
                    pass
            conn = None
        sleep(BUSY_POLL_S if clock() - last_job < BUSY_FOR_S else IDLE_POLL_S)


def main() -> int:
    import psycopg

    from trading.config import load_settings

    settings = load_settings()
    if not settings.database_url:
        print("backtest worker: DATABASE_URL is required", file=sys.stderr)
        return 2
    url = settings.database_url
    stopping: list[int] = []
    signal.signal(signal.SIGINT, lambda s, _f: stopping.append(s))
    signal.signal(signal.SIGTERM, lambda s, _f: stopping.append(s))
    owner = f"{platform.node() or 'host'}:{os.getpid()}"
    print(f"backtest worker {owner}: data cache {default_cache_dir()}", flush=True)

    def sleep(seconds: float) -> None:
        end = time.monotonic() + seconds
        while not stopping and time.monotonic() < end:
            time.sleep(0.2)

    serve(lambda: psycopg.connect(url, autocommit=True, connect_timeout=10, prepare_threshold=None),
          owner, MonthCache(default_cache_dir()), lambda: bool(stopping), sleep=sleep)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
