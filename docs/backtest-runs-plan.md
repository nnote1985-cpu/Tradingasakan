# Backtest runs from a bot profile draft (Sprint 1)

Goal: open a saved draft in Settings → Bot profiles, pick a revision and a period, press
**Run backtest**, and read what the recipe would have done: every buy and sell with its
reason and cost, skipped signals, stops, HALT, and the equity curve against buy & hold.
Approved 2026-12-19 for Sprint 1 only (S1-01..S1-07 of Note's build plan). Nothing here
sends orders to Testnet or a real account, and drafts stay `execution_supported=false`.

## Pull requests

| PR | Contents | Plan items |
|---|---|---|
| 1 | `trading/backtest_runs/` dataset, spec, engine + hand-computed tests, this plan | S1-01..S1-04 |
| 2 | Migration `backtest_runs` (+ fingerprint), job store, research worker, API endpoints | S1-05, API |
| 3 | Web: Run backtest on the draft page, run history and result page; `npm run dev` starts the worker | S1-06, S1-07 |

The migration is tested on a throwaway Postgres; applying it to Supabase waits for Note.

## Data (S1-01)

- BTCUSDT **spot** 1h bars from `data.binance.vision` monthly archives. Each zip is checked
  against its published sha256 and kept in a local cache (`BACKTEST_DATA_DIR`, default
  `~/.cache/tradingasakan/klines`). Bars never come from Supabase, so a run costs no egress
  for data.
- A run records the month files and their hashes plus one `dataset_hash`, and lists every
  missing hour. A hole longer than 48 hours in the loaded range stops the run with its
  location; shorter exchange outages are shown in the result.
- **C2 guard:** no month from 2026-01 is ever requested, and the latest allowed end is
  2026-01-01 00:00 UTC (C2 = 2026-01..10 stays unseen; later dates would need C2 bars for
  warm-up). Lifting this is Note's decision.
- Warm-up: each strategy needs history before its weight stops depending on where data starts
  (`WARMUP_BARS`, measured by the library's start-up test; ATR stops need 3 x period). The
  spec loads that much before the start, and refuses a start too early for the archive with
  the earliest possible date.

## Freezing a revision (S1-02)

The run spec stores the whole draft body, its revision and hash, the dates, cash, cost model,
risk policy, dataset id and engine version; the worker reads only the spec. The server
recomputes the body hash and refuses a mismatch, a strategy whose catalog version changed,
params that are not pinned, and anything not BTCUSDT spot.

## Simulation rules (S1-03, S1-04)

- Cash or BTC only, no leverage, no shorts, one position at a time, no adding while held.
- Clock: decisions at each close of the main timeframe (preset: daily 00:00 UTC), using only
  bars closed by then; fills at the open of the first valid 1h bar at or after the decision.
  Each trade keeps decision time and fill time separately.
- Custom: buy when the trend filter (if any) is above 0 and the entry weight is higher than at
  the previous decision; sell when the exit weight falls (the entry's own weight, or the
  separate exit rule). A run starts with a previous weight of 0, so a signal already on at the
  start buys at the first decision. Preset: the combined weight (`average` /
  `main_with_filters`) is the entry and exit weight.
- Order per decision: HALT → stop → strategy exit → entry. No re-entry at the first decision
  after a forced sell (stop or HALT).
- Stops: fixed percent of the fill, ATR (main timeframe, at the decision), or trailing ATR (2 x
  ATR below the highest high of closed 1h bars, moved after each 1h close, effective next
  hour). A 1h open below the stop fills at that open; otherwise at the stop. Both with stop
  slippage.
- Size: equity x Risk/Trade % / loss per BTC at the stop (fees and stop slippage included),
  capped by cash, target weight x equity and Max Exposure x equity, rounded down to 0.00001
  BTC, skipped below 5 USDT with the reason.
- HALT (`halt25-v1`): drawdown from the equity peak reaches 25% at a 1h close → sell at the
  next open and stay out to the end. The result reports the drawdown at the trigger and at the
  sale, even past 25%. RESUME schedules are not simulated in Sprint 1.
- Costs: `spot-base-v1` fee 0.10% and slippage 0.02% per side, stop slippage 0.05%;
  `spot-2x-v1` doubles all three. Fees are charged in USDT.
- Buy & hold benchmark: all cash into BTC at the first open of the period, same costs.
- Limits shown with every result: 1h price order inside an hour is unknown; HALT is checked
  on closes; this is not a replay of the Guardian's tick monitoring.

## Jobs and storage (S1-05, PR 2)

- Table `trading.backtest_runs`: one row per run with request id, author, spec (incl. the full
  draft body), spec hash, status `queued → running → succeeded | failed`, lease, attempts,
  engine version, git commit, dataset hash, summary, error, and the result gzip-compressed
  (`bytea`, ~10-30 KB for 4 years of daily points and trades). Results are written in the same
  update that marks the run `succeeded`, so a failed run never shows half a report.
- The research worker is its own process (`python -m trading.backtest_runs.worker`), never a
  trading worker, with no exchange credentials. It claims one run with a lease; an expired
  lease is retried up to 3 attempts. It polls every 3 s for 5 minutes after the last job and
  every 30 s otherwise, and `npm run dev` starts it beside the API, so it only runs while the
  web is in use on Note's PC.
- Same `request_id` with the same content returns the same run; different content → 409.

## API

| Endpoint | Role | |
|---|---|---|
| `POST /api/v1/backtest-runs` | operator | draft id + revision + hash + period + cash + cost model → 202 with `run_id` |
| `GET /api/v1/backtest-runs` | viewer | history, filter by draft and status |
| `GET /api/v1/backtest-runs/{id}` | viewer | status, frozen spec, summary, events, or the failure reason |
| `GET /api/v1/backtest-runs/{id}/trades` | viewer | trades and skipped signals, paged |
| `GET /api/v1/backtest-runs/{id}/equity` | viewer | daily equity, buy & hold and drawdowns |
| `GET /api/v1/backtests` | viewer | unchanged (R7 and other committed research results) |

The browser never sends code, paths or a recipe body: the server reads the stored revision.
