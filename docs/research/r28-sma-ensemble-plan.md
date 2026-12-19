# R28: R10a with three SMA lengths at once (pre-declared)

Written 2026-12-19, before any R28 backtest was run. Note asked for one or two new plans before C2;
this is the first one (recommended in thread "ทดสอบ F3 และแผนหมุน BTC/ETH"). C2 (2026-01 → 10), ETH-2
and ETH 2026 are not loaded.

## Idea

R10a puts the whole book on one switch: the ±2% band around SMA100. In 2025 that switch flipped 19
times (`pathA-2025-analysis`). R28 splits the book into three equal parts, each with the same ±2%
band latch but on SMA50, SMA100 and SMA200 of the daily perp close. The BTC weight becomes
0, ⅓, ⅔ or 1, so one wrong flip moves only a third of the book. 50/100/200 are the common round
lengths and are fixed now; nothing is tuned.

- **E (candidate):** w = funding factor × mean(band50, band100, band200), funding factor exactly as
  R10a (0.5 when funding is hot). Spot, R15 data and costs, `simulate_weights` (trades only the
  change at the next day's open, fee 0.10% + 2 bps).
- **R10a:** the same code with only band100 (the benchmark).
- Also printed, not candidates: band50-only and band200-only, and BTC buy & hold.

## Windows

- **dev 2022-05-01 → 2026-01-01** (seen). Daily data loaded from 2021-06 so SMA200 is ready.
- **C1 2020-04-15 → 2022-01-01** (spent, second screen). Data from 2019-09 (BTC perp starts
  2019-09-08), so SMA200 is ready by the start.

## Pass (fixed now; stricter than before because dev is seen and this is one of several ideas)

1. dev: Sharpe(E) ≥ Sharpe(R10a) + 0.05 **and** max DD(E) ≤ max DD(R10a);
2. dev with costs × 2: Sharpe(E) > Sharpe(R10a);
3. C1: Sharpe(E) ≥ Sharpe(R10a) **and** max DD(E) ≤ max DD(R10a) + 3 points.

Pass → candidate for a paper book next to R10a and 3a (Note's call), and a third line in the C2
test. Fail → recorded; no other length set is tried.

Runner: `research/spike/run_r28.py`; outputs `/mnt/project-files/r28-results/`.

**Amendment before any C1 simulation (2026-12-19):** the BTC perp 1h archive starts 2020-01, not
2019-09, so on C1 the three bands are computed on spot daily closes for 2019-06 → 2019-12 joined to
the perp daily closes from 2020-01 (warm-up only; every traded day is inside 2020-04-15 → 2021 as
before). Dev is unchanged.

## Result (run once 2026-12-19, `research/spike/run_r28.py`; outputs `/mnt/project-files/r28-results/`)

| window | run | net (per year) | Sharpe | Sharpe costs × 2 | max DD | 2025 |
| --- | --- | --- | --- | --- | --- | --- |
| dev 2022-05 → 2025 | **E 50/100/200** | +224% (38%) | 1.00 | 0.97 | 27.5% | −1% |
| | R10a | +245% (40%) | 1.00 | 0.98 | 26.0% | +5% |
| | band50 only | +193% (34%) | 0.90 | 0.86 | 29.5% | −4% |
| | band200 only | +213% (36%) | 0.86 | 0.85 | 29.4% | −7% |
| | BTC B&H | +133% (26%) | 0.46 | | 60.2% | −6% |
| C1 2020-04-15 → 2021 | **E 50/100/200** | +410% (158%) | 1.99 | 1.96 | 21.2% | |
| | R10a | +443% (168%) | 1.93 | 1.90 | 23.2% | |
| | band50 only | +581% (206%) | 2.36 | 2.33 | 19.4% | |
| | band200 only | +236% (103%) | 1.36 | 1.33 | 37.0% | |
| | BTC B&H | +572% (204%) | 1.54 | | 53.1% | |

R10a here reproduces the official numbers (dev 1.00 / 26.0%, C1 1.93 / 23.2%).

**Fails** criteria 1 and 2 (dev: same Sharpe, DD 27.5% vs 26.0%); passes 3 (C1). Splitting the
switch did not soften 2025: SMA50 and SMA200 whipsawed or lagged worse than SMA100 there, so the
blend was −1% vs +5%. Recorded as failed; no other length set is tried. (band50 alone looks best on
C1 but worst-but-one on dev: the same seen-window pattern as R22's SMA50, not a candidate.)
