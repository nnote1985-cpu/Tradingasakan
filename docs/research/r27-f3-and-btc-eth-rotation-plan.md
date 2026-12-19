# R27: F3 (R10a + carry on idle cash) and BTC/ETH rotation (pre-declared)

Written 2026-12-19, before any R27 backtest was run. Note asked ("โอเค งั้น f3 กับ 1 ลองเทสดูก่อนกับ c1
ก็ได้") to test two candidates beside the paper books `pathA-r10a` (R10a) and `pathA-r10a-hedge` (3a),
using C1 and without touching any reserved data.

## Data that stays untouched

- **BTC C2 (2026-01 → 2026-10)**, **ETH-2 (2022 → 2025)** and **ETH 2026** are not downloaded or loaded.
  The runner refuses any ETH or BTC row dated 2022-01-01 or later.
- This means the rotation **cannot** be run on the BTC dev window 2022-05 → 2025: it needs ETH prices
  there, and those are ETH-2. Running it there is Note's call and is not part of R27.

## Part A: F3 versus 3a (no new simulation)

F3 was run once in R15 (`docs/research/r15-futures-search-plan.md`, PR #92). 3a is R20 at s = 1.0
(`docs/research/r20-layer1-r10a-plan.md`, PR #97), the book running since 2026-11-16. Both hold R10a
on spot; on the idle share (1 − w) both hold extra spot 0.5 × (1 − w) and a perp short 0.5 × (1 − w).
The only difference: **F3 turns that carry on only when the 7-day mean funding is above 0.005%/8h;
3a keeps it on always.** So F3 is 3a with a funding filter, not a different idea.

R27 does not re-run either. It reads the stored equity curves (`/mnt/project-files/r15-results/`,
`/mnt/project-files/r20-results/`) and reports, on dev 2022-05 → 2025 and C1 2020-04-15 → 2022-01-01:
net, annual return, Sharpe, max DD for R10a, 3a, F3 and BTC buy & hold, plus the correlation of daily
returns F3 vs 3a.

**Rule for a separate F3 paper book (fixed now):** only if F3 beats 3a by Sharpe ≥ 0.05 on **both**
dev and C1, or F3's daily returns correlate with 3a's below 0.98 (it behaves differently enough to
learn something). Otherwise F3 is recorded as "covered by 3a" and no book is opened.

## Part B: BTC/ETH rotation (new rule, one primary run)

Spot only, daily decisions at the UTC close, filled at the next day's open; fee 0.10% per side and
2 bps slippage (`RegimeCosts`), the same as every spot run. A switch BTC → ETH pays both a sell and a buy.

- **Trend state per coin:** R10a's band on its own spot close: in when close > SMA100 × 1.02, out
  when close < SMA100 × 0.98 (sticky between). No funding rule: ETH funding does not exist before
  late 2019, so the funding half-size is left out of every run in Part B, benchmarks included.
- **Momentum per coin:** 90-day return, close / close 90 days earlier − 1.
- **ROT (primary):** if both coins are in, hold 100% of the one with the higher 90-day return; if
  one is in, hold it; if neither, cash. No switch buffer. Only one parameter is new (90 days).
- **EW (control, not a candidate):** 50% of starting equity runs BTC R10a, 50% runs ETH R10a, never
  rebalanced. If ROT cannot beat EW, picking a coin adds nothing over simply owning both.
- Benchmarks: BTC R10a (no funding rule), ETH R10a (no funding rule), BTC B&H, ETH B&H, 50/50 B&H.

**Windows** (all already seen or spent; daily spot klines from 2018-01 for warm-up):
- **W-A 2018-04-11 → 2020-04-15**: before C1. BTC was used here by R23/R24, ETH by R21 (ETH-1S).
  It includes the 2018 bear, the 2019 rally and the March 2020 crash.
- **C1 2020-04-15 → 2022-01-01**: second screen, as Note asked.
- Also reported: the full span 2018-04-11 → 2022-01-01 and each calendar year.

**Pass (fixed now), on both W-A and C1:**
1. Sharpe(ROT) > Sharpe(BTC R10a), and
2. max DD(ROT) ≤ max DD(BTC R10a) + 5 points, and
3. Sharpe(ROT) > Sharpe(EW).

Known before running: ETH rose far more than BTC in 2020–21, so any rule that leans to ETH looks good
on C1; ETH also fell ~90% in 2018 and its R10a drawdowns were 55–66% in R21. C1 alone is weak evidence,
which is why W-A must pass too.

**After the run:** pass → still not a paper book yet: it would need one check on 2022 → 2025, which
spends ETH-2 (Note's decision). Fail → recorded, no retuning, no second momentum length.

Runner: `research/spike/run_r27.py`; outputs `/mnt/project-files/r27-results/`.
