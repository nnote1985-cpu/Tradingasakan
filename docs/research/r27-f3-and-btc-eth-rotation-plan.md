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

## Result (run once 2026-12-19, `research/spike/run_r27.py`, plan @ aa82584; outputs `/mnt/project-files/r27-results/`)

### Part A: F3 is the same as 3a

| window | run | net (per year) | Sharpe | max DD |
| --- | --- | --- | --- | --- |
| dev 2022-05 → 2025 | R10a | +245% (40%) | 1.00 | 26.0% |
| | 3a | +257% (41%) | 1.03 | 25.5% |
| | F3 | +252% (41%) | 1.01 | 25.6% |
| | BTC B&H | +133% (26%) | 0.46 | 60.2% |
| C1 2020-04-15 → 2021 | R10a | +443% (168%) | 1.93 | 23.2% |
| | 3a | +488% (181%) | 2.02 | 22.8% |
| | F3 | +489% (181%) | 2.02 | 22.8% |
| | BTC B&H | +572% (204%) | 1.54 | 53.1% |

F3 vs 3a: Sharpe gap −0.013 (dev) and +0.002 (C1); daily-return correlation 0.99998 and 0.99999.
**No separate F3 book** by the declared rule: the funding filter changes almost nothing, and 3a
already measures this idea forward.

### Part B: rotation fails every criterion on both windows

| window | run | net (per year) | Sharpe | max DD |
| --- | --- | --- | --- | --- |
| W-A 2018-04-11 → 2020-04-15 | **ROT** | −5% (−2%) | −0.03 | 62.3% |
| | EW control | +21% (10%) | 0.21 | 44.2% |
| | BTC R10a | +53% (24%) | 0.47 | 39.4% |
| | ETH R10a | −10% (−5%) | −0.09 | 62.3% |
| | BTC B&H | 0% | 0.00 | 67.4% |
| C1 2020-04-15 → 2021 | **ROT** | +552% (198%) | 1.27 | 62.7% |
| | EW control | +750% (248%) | 1.69 | 50.0% |
| | BTC R10a | +510% (187%) | 1.71 | 30.0% |
| | ETH R10a | +990% (303%) | 1.54 | 59.7% |
| | BTC B&H | +572% (204%) | 1.54 | 53.1% |
| | ETH B&H | +2217% (525%) | 1.89 | 57.2% |

(Part B runs use no funding rule, so BTC R10a here is 1.71 / 30% on C1, not the official 1.93 / 23%.)
Full span 2018-04 → 2021: ROT Sharpe 0.64 / DD 65.5% vs BTC R10a 1.12 / 39.4%, EW 1.04 / 46.8%.

- **Fails 1, 2 and 3 on both W-A and C1.** Even on C1, the ETH bull run, ROT has a lower Sharpe than
  BTC R10a and twice its drawdown.
- Why: the 90-day leader is usually the coin that has just run hardest, so ROT sits in ETH right
  before its sharpest falls (2018, March 2020, May 2021: DD 62%) and pays 36 coin switches. Holding
  both (EW) beats picking one, and BTC R10a alone beats both on risk.
- Recorded as failed; no other momentum length is tried. ETH-2 does not need to be spent on it.
