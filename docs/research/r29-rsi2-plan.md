# R29: RSI2 buy-the-dip, uptrend (U) and bear-only bounce (B) (pre-declared)

Written 2026-12-19, before any R29 backtest was run. Note asked for a bot that works only in a clear
bear market, and shared a list that includes "RSI2 buy pullbacks in an uptrend". Shorting in a bear
market already failed three times (R17, R23, R24), so the bear-only idea here is **long only, spot**:
buy deep oversold days inside a clear bear trend and sell the bounce. C2, ETH-2 and ETH 2026 are not
loaded (guard at 2022-01-01 for ETH, 2026-01-01 for BTC).

## Rules (daily UTC closes, fill at the next day's open, fee 0.10% + 2 bps per side, 1x, spot)

- RSI2 = Wilder RSI with period 2 on the daily close.
- **U (uptrend dip, the list's rule as written):** enter when close > SMA200 and RSI2 ≤ 10; exit when
  close > SMA5.
- **B (bear-only bounce):** the bot is **off** unless the bear is clear: close < SMA200 **and** SMA200 is
  lower than 20 days earlier (R17's definition). Then enter when RSI2 ≤ 10; exit when close > SMA5,
  or after 10 days in the trade, or when a close is 10% below the entry fill. The regime is checked
  only at entry; an open trade is managed by its exits.
- Standalone: 100% of equity when in a trade, cash otherwise.
- **With R10a:** weight = w + (1 − w) × s, where w is R10a's band (±2% on SMA100, no funding rule, so
  the same code runs on every window) and s is 1 while U or B holds a trade. R10a + U, R10a + B,
  R10a + U + B (s = 1 if either holds).

## Data and windows (all seen or spent)

BTCUSDT spot daily klines 2017-08 → 2025-12 (SMA200 ready by 2018-03); ETHUSDT spot 2017-08 → 2021-12.
- BTC W-A 2018-04-11 → 2020-04-15 (2018 bear); BTC C1 2020-04-15 → 2022-01-01; BTC dev
  2022-05-01 → 2026-01-01 (2022 bear, late-2025 drop); BTC full 2018-04-11 → 2026-01-01.
- ETH-1S 2018-04-11 → 2022-01-01, B only (cross-check of the bear rule; ETH-1 is spent).

## Pass (fixed now)

**B as a bear bot (judged against cash, as Note judged short-only):**
1. BTC full: net > 0 after costs, profit factor ≥ 1.3, and ≥ 15 trades;
2. net ≥ 0 in at least two of the bear stretches 2018, 2022, 2025 (calendar years, BTC);
3. ETH-1S: net > 0.

**U and the combinations (judged against R10a on the same code):**
4. R10a + X beats R10a by Sharpe ≥ 0.05 on dev **and** W-A, Sharpe not lower on C1, and max DD
   no more than 2 points higher on each window.

B passes if 1–3 hold; a combination passes if 4 holds. Nothing else (other RSI levels, other exits)
is tried after the run.

Runner: `research/spike/run_r29.py`; outputs `/mnt/project-files/r29-results/`.

## Result (run once 2026-12-19, `research/spike/run_r29.py`; outputs `/mnt/project-files/r29-results/`)

BTC, net (per year) / Sharpe / max DD:

| run | W-A 2018-04 → 2020-04 | C1 2020-04 → 2021 | dev 2022-05 → 2025 | full 2018-04 → 2025 |
| --- | --- | --- | --- | --- |
| B alone (bear bounce) | −29% / −0.40 / 40.5% | +11% / 0.71 / 5.5% | −32% / −0.52 / 44.9% | −42% / −0.27 / 57.6% |
| U alone (uptrend dip) | −4% / −0.11 / 20.1% | +11% / 0.20 / 33.2% | +46% / 0.58 / 23.3% | +56% / 0.27 / 33.8% |
| R10a (spot, no funding rule) | +53% / 0.47 / 39.4% | +510% / 1.71 / 30.0% | +268% / 1.01 / 21.6% | +2983% / 1.00 / 43.0% |
| R10a + U | +30% / 0.28 / 40.6% | +409% / 1.46 / 45.5% | +279% / 0.99 / 31.7% | +2153% / 0.87 / 45.5% |
| R10a + B | +8% / 0.07 / 53.7% | +553% / 1.77 / 30.0% | +151% / 0.62 / 47.4% | +1768% / 0.74 / 59.8% |
| R10a + U + B | −8% / −0.06 / 57.7% | +444% / 1.52 / 45.5% | +159% / 0.62 / 47.4% | +1265% / 0.64 / 61.1% |
| BTC B&H | 0% / 0.00 / 67.4% | +572% / 1.54 / 53.1% | +133% / 0.46 / 60.2% | +1180% / 0.52 / 76.6% |

Trades (full BTC): B 53 trades, win rate 68%, profit factor 0.84, worst −40% (12 March 2020 gap
through the close stop); U 67 trades, win rate 72%, profit factor 1.60, worst −22%. ETH-1S B: 23
trades, profit factor 0.87, net −22%. B by bear year: 2018 −22%, 2022 −31%, 2025 +5%.

- **B fails all three bear-bot criteria.** It wins often (68%) but small, and the losers are the
  crash legs of the bear (2018, March 2020, 2022) where the bounce never came. Same lesson as R17,
  R23 and R24 from the long side: in BTC bear markets the daily signals tried here have no edge.
- **U as written is positive alone** (profit factor 1.6, dev +46% at Sharpe 0.58) but adds nothing
  to R10a: it buys dips while R10a is already in or just stepped out, so it mostly re-adds risk at
  the wrong time (R10a + U DD 31.7% vs 21.6% on dev). Every combination fails criterion 4.
- Recorded as failed; no other RSI level or exit is tried.
