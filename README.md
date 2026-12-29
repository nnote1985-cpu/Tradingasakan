# Tradingasakan

Research-first crypto trading platform for BTCUSDT: strategy research and backtests, paper
books, bots on the Binance Spot Testnet, a manual desk on Binance USDM Futures Demo, and a web
app to watch and configure all of it.

**No real money.** Bots run on Testnet and the futures desk on Demo. LIVE mode is not available
in this build (`LIVE_SUPPORTED_IN_BUILD=False`), whatever the environment says.

## What is here

| Part | Path | What it does |
| --- | --- | --- |
| Web app | `apps/web` | React 19 + Vite. Home summary, bots (config from the web), charts, backtest runs, paper runs and the paper compare page, Futures desk, workers and operations. Live updates over one SSE stream. |
| API | `apps/api/api` | FastAPI. Reads Supabase, verifies the Supabase JWT, operators allowlisted in `trading.operator_roles`. Places no orders itself; operator requests (HALT/RESUME, futures tickets) go through tables the workers read. |
| Testnet worker | `backend/src/trading/runtime`, `scripts/testnet_worker.py` | One process per account (DEFAULT, AI, BOT1, SYS). Strategy decisions, orders, fills, reconciliation, Guardian (HALT at 25% drawdown), writer lease. |
| Futures desk worker | `backend/src/trading/futures`, `scripts/futures_worker.py` | Syncs the Demo account and places manual tickets: market entry plus an exchange-side stop and take-profit. |
| Backtest runs | `backend/src/trading/backtest_runs` | Runs backtests queued from bot-profile drafts on the web. |
| Paper runs | `backend/src/trading/paper_runs` | Paper books started from backtest results, stepped hourly. |
| Research | `research/`, `docs/research/` | Pre-declared research plans (R-numbers) and their runners. Results summary: `docs/research/results-register.md`. |
| Daily paper books | `scripts/paper_trade_*.py` | Older JSON paper books (R10a, 3a hedge, E1 ...), see `docs/source-of-truth.md`. |
| Database | `supabase/migrations` | Postgres schema `trading` on Supabase: append-only, double-entry ledger, guard triggers, RLS. `supabase/schema_fingerprint.txt` tracks the applied schema. |
| Deploy | `deploy/systemd` | systemd units for the VM: Testnet workers, futures worker, paper runner, order book collector, daily Telegram summary. |

Plans and status: `docs/platform-development-plan.md` (roadmap), `docs/m*-plan.md` (one per
milestone), `docs/adr/` (decisions).

## Run

### Start the web and API together

Set up dependencies once with `uv sync` and `pnpm --dir apps/web install --frozen-lockfile`.
Copy `.env.example` to `.env` at the repository root and fill in the backend values.
Configure frontend values in `apps/web/.env.local`.

From the repository root:

```bash
npm run dev
```

This starts the API at `http://localhost:8000` with Python code reload and the web
at `http://localhost:5173` with Vite hot reload. Press `Ctrl+C` to stop both.
Restart the command after changing the backend `.env` file.
For `npm run dev`, root `.env` values override inherited terminal variables so
stale exported credentials do not mask changes to the local file.
The launcher uses Node's built-in APIs; no root dependency install is needed.

### Research commands

```bash
uv sync
uv run pytest
uv run python research/spike/download_data.py      # needs access to data.binance.vision
uv run python research/spike/run_backtest.py       # writes reports/spike/
uv run python research/spike/run_power.py
```

## Phase 1 Foundation: local commands

```bash
uv sync                      # Python 3.13, locked dependencies
uv run ruff check .          # lint
uv run mypy                  # strict types on Foundation modules
uv run pytest -q             # unit tests + migrations on a throwaway local PostgreSQL (needs PG server binaries; set PG_BIN if not under /usr/lib/postgresql)

# API shell (copy .env.example to .env at the repository root and fill in your values)
uv run uvicorn --factory api.main:app_from_env --app-dir apps/api --port 8000
```

The API automatically reads the repository root `.env` file as UTF-8, regardless of
the working directory. Process environment variables override `.env` values.
Keep secrets in `.env` (gitignored); never commit them. Frontend settings remain
in `apps/web/.env.local` using the `VITE_` variables defined in `apps/web/src/config.ts`.

Mode defaults to SHADOW. LIVE is unavailable in this build, even with
`LIVE_ENABLED=true` and `APP_ENV=production`.
Operators are allowlisted in `trading.operator_roles`; roles in the JWT are ignored.
