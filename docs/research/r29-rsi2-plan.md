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
