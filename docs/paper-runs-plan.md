# Paper books from a backtest run (Sprint 3)

Goal: on the result page of a finished backtest run, press **Open paper book**. A new paper
book starts at the next 00:00 UTC with the run's frozen rules and its own starting cash, runs
forward on live 1h bars with the **same `simulate()` as the backtest**, and the web shows its
decisions (including why it did not trade), simulated fills, daily equity, and a comparison
with a replay of the same period on Binance's archive. Requested by Note 2026-12-19 (Sprint 3
of the build plan; Sprint 2 skipped for now). No orders go to Testnet or a real account.

## What does not change

- The 9 existing paper books, their JSON source of truth (`docs/source-of-truth.md`), the
  daily routine and the `trading.*` ledger mirror are not touched. New books live in their
  own tables and are not mirrored into the ledger in this sprint.
- Live trading workers are not touched. The paper runner is its own process with no exchange
  keys; it reads public market data only.
- Editing a draft later never changes a running book: the book copies the run's frozen spec
  (whole draft body, revision, hash, cost model, risk policy, engine version).

## Pull requests

| PR | Contents |
|---|---|
| 1 | This plan; `trading/paper_runs/` live bars, paper spec, step (run `simulate` to the last closed hour and turn the result into keyed events); `simulate(..., journal=True)` adds a decision log and end state; tests for replay, restart and reconciliation |
| 2 | Migration `paper_runs` (+ fingerprint), runner process, systemd unit, API endpoints |
| 3 | Paper vs replay (`compare.py`, daily archive, runner step, `/compare` endpoint); web: Open paper book on a run, paper list (`#backtest/paper`) and book page (`#backtest/paper/<id>`) with decisions, fills, daily equity and the comparison |

The migration is tested on a throwaway Postgres; applying it to Supabase waits for Note.

## Clock and data

- Bars: BTCUSDT spot 1h from Binance's public market-data REST (`data-api.binance.vision`,
  no key), closed bars only. Each bar is stored once in `trading.paper_bars` with the time it
  was first seen; a later fetch never overwrites it, so a replay sees exactly what the book saw.
- Every hour, a little after the bar closes, the runner fetches new closed bars and, for each
  running book, calls `simulate(spec with end = last closed hour)`. That is the backtest's
  own clock: a decision at T uses bars closed by T and fills at the open of the 1h bar that
  starts at T, and stops/HALT use 1h high/low/close. Because the fill needs that bar's
  high/low for the stop check, the book records a decision at T after the bar closes
  (about T + 1h); the price is still the T open, as in the backtest.
- Warm-up: indicators need history before the start (the same `warmup()` as the backtest,
  e.g. ~120 days for SMA100 on 1d). The runner backfills those bars from REST when a book
  opens. They include 2026 bars, as the existing paper books' indicators already do; no
  result is computed or shown for any day before the book's start, so C2 stays an unused
  test set. The archive replay below loads only days from the book's start on.
- A hole of more than 48 hours, or bars that cannot be fetched, stops the step with the
  reason shown on the book; it retries next hour. Shorter holes behave as in the backtest.

## Keys that make restarts safe

`simulate` is deterministic, so rerunning it from the start over the stored bars gives the
same past. Each step turns the result into events with a stable key and inserts them with
`on conflict do nothing`:

| Event | Key |
|---|---|
| decision (weights, filter, action or the reason for none) | `decision:<decided_at>` |
| buy fill / sell fill (price, qty, fee, cash and BTC after) | `buy:<filled_at>` / `sell:<filled_at>` |
| skipped signal | `skip:<decided_at>` |
| HALT | `halt:<at>` |
| daily mark (cash, BTC, equity, buy & hold) | `(book, day)` row in `paper_daily` |

A restart mid-step therefore cannot duplicate anything. If a recomputed event under an
existing key has different content (a code or data change), the book stops as `diverged`
with both versions shown instead of rewriting history. A book refuses to step if the code's
`ENGINE_VERSION` differs from the one in its spec.

## Reconcile before showing results

Cash and BTC are rebuilt from the fill events alone (start cash − buys − fees + sells) and
compared with the engine's end state at each step; a mismatch above 0.01 USDT or 1e-8 BTC
stops the book as `diverged`. Every daily mark lists cash, BTC, last price and equity so each
number can be traced to fills.

## Paper vs replay (compare page)

Once Binance publishes the daily archive file (next day), the runner replays each finished day:
the same spec over archive bars for the book's days (warm-up bars as the book saw them), and
reports, per day: bars whose OHLC differ from what the book saw and by how much, how late
each live bar was seen, decisions whose action differs, fills whose price or qty differ, and
the equity gap split into price data vs costs. Archive days before 2026-11-01 are never
requested (C2 guard).

## Storage and egress

| Table | Rows | Written |
|---|---|---|
| `trading.paper_runs` | one per book: source run id, frozen spec + hash, status, start, cash, last step, last error, small current state | at open; one update per hour |
| `trading.paper_bars` | one per hour, shared by all books | 24 inserts/day |
| `trading.paper_events` | decisions and fills (a daily book: ~1-3/day) | on change only |
| `trading.paper_daily` | one per book per day | once a day |
| `trading.paper_compare_days` | one per book per day, small JSON | once a day |

Writes are inbound and tiny; the runner keeps bars and event keys in memory and reads the
database only when it starts. The web reads a book only when its page is open. Expected
egress: well under 1 MB/day per book.

## API

| Endpoint | Role | |
|---|---|---|
| `POST /api/v1/paper-runs` | operator | `source_run_id` (a succeeded run) + `initial_cash` + optional name → 202 with `paper_id` and `start_at`; same `request_id` returns the same book |
| `GET /api/v1/paper-runs` | viewer | books, optionally for one run |
| `GET /api/v1/paper-runs/{id}` | viewer | frozen spec, status, last step, last error, state, summary |
| `GET /api/v1/paper-runs/{id}/events` | viewer | decisions, fills, skips, HALT; filter by kind, page by `before` |
| `GET /api/v1/paper-runs/{id}/daily` | viewer | daily cash, BTC, close, equity and buy & hold |
| `GET /api/v1/paper-runs/{id}/compare` | viewer | one Paper vs replay report per finished day |
| `POST /api/v1/paper-runs/{id}/stop` | operator | running → stopped (kept, never deleted) |

## Where it runs

The runner is `python -m trading.paper_runs.runner`, installed as its own systemd service
`tradingasakan-paper` on the Oracle VM (Note chose this 2026-12-19). It uses the workers' uv
environment but a separate env file holding only `DATABASE_URL`, no exchange keys, and never
touches the existing worker, order book or futures services. Note installs it once.

## Pass criteria (from the build plan)

- Replaying the stored bars gives the same decisions and fills (test + compare page).
- Restarting in the middle of a step creates no duplicate events (test).
- Every difference in cash and BTC between the book and the replay is explained (compare page).
