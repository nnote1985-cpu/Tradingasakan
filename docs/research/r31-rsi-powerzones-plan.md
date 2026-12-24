# R31: RSI PowerZones (Connors) on BTC spot (pre-declared)

Written 2026-12-24, before any R31 backtest was run. Note sent screenshots of a reel ("ท่าเทรดที่ Win Rate
สูงที่สุด", SPY 1993–2017, 147 trades, 136 wins, 92.52%) and asked whether it works on BTC. Closest past work
is R29 (RSI2 uptrend dip, failed as an add-on to R10a). New here: RSI(4), a second unit, exit on RSI > 55.
C2, ETH-2 and ETH 2026 are not loaded (same guards as R29).

## Rules as shown in the reel (daily UTC closes, fill at next day's open, fee 0.10% + 2 bps per side, spot, 1x)

- RSI4 = Wilder RSI, period 4, on the daily close.
- **Unit 1:** flat, close > SMA200 and RSI4 < 25 → buy one unit.
- **Unit 2:** holding one unit and a later close has RSI4 < 20 → buy one more, equal size. (The SMA200 filter
  is for the first entry only, as in the reel's chart.) At most 2 units.
- **Exit:** RSI4 > 55 at the close → sell everything. No stop loss, no time stop (none shown).
- Sizing: one unit = 50% of equity, so two units = 100% (no leverage). A variant **P100** uses 100% on unit 1 and
  skips unit 2, to show what the second unit adds.
- **With R10a:** weight = w + (1 − w) × s (s = 0, 0.5 or 1), same code and band as R29.

## Windows (all seen or spent): BTC W-A 2018-04-11 → 2020-04-15, C1 2020-04-15 → 2022-01-01, dev 2022-05-01 →
2026-01-01, full 2018-04-11 → 2026-01-01. ETH-1S 2018-04-11 → 2022-01-01 standalone only, as a cross-check.

## Pass (fixed now)

1. **Standalone claim:** on BTC full, win rate ≥ 85% **and** profit factor ≥ 1.5 (does the reel's high win
   rate carry over, and is it worth anything after the losers).
2. **Add-on:** R10a + PZ beats R10a by Sharpe ≥ 0.05 on dev **and** W-A, Sharpe not lower on C1, max DD no more
   than 2 points higher on each window (R29's criterion 4).

Only 2 decides whether PZ can go anywhere near a bot. Nothing else (other RSI levels, stops) is tried after.

Runner: `research/spike/run_r31.py`; outputs `/mnt/project-files/r31-results/`.

## Result (run once 2026-12-24, `research/spike/run_r31.py`; outputs `/mnt/project-files/r31-results/`)

BTC, net / Sharpe / max DD:

| run | W-A 2018-04 → 2020-04 | C1 2020-04 → 2021 | dev 2022-05 → 2025 | full 2018-04 → 2025 |
| --- | --- | --- | --- | --- |
| PZ alone (2 × 50%) | +9% / 0.27 / 20.4% | −10% / −0.22 / 34.7% | +47% / 0.66 / 19.6% | +44% / 0.25 / 34.7% |
| P100 alone (1 × 100%) | +19% / 0.43 / 21.7% | −7% / −0.14 / 39.1% | +36% / 0.42 / 23.3% | +50% / 0.23 / 39.1% |
| R10a | +53% / 0.47 / 39.4% | +510% / 1.71 / 30.0% | +268% / 1.01 / 21.6% | +2983% / 1.00 / 43.0% |
| R10a + PZ | +43% / 0.38 / 39.4% | +359% / 1.34 / 47.1% | +319% / 1.06 / 30.6% | +2370% / 0.88 / 50.2% |
| R10a + P100 | +40% / 0.36 / 39.4% | +360% / 1.35 / 46.9% | +335% / 1.08 / 30.6% | +2411% / 0.89 / 50.1% |
| BTC B&H | 0% / 0.00 / 67.4% | +572% / 1.54 / 53.1% | +133% / 0.46 / 60.2% | +1180% / 0.52 / 76.6% |

PZ trades, full BTC: 44 trades, win rate 75% (not 92%), average win +4.2%, average loss −5.1%, profit factor
1.76, worst −24% of equity (entered 2021-05-13, both units filled, sold 2021-06-03 into the May 2021 crash),
in the market 338 of ~2,820 days. ETH-1S cross-check: 21 trades, win 81%, PF 4.6, +108%.

- **Criterion 1 fails:** win rate 75% < 85% (PF 1.76 passes). The reel's 92% does not carry over to BTC.
- **Criterion 2 fails on all three windows:** small Sharpe gain on dev (+0.05/+0.07) but DD +9 points; W-A and
  C1 worse. Same pattern as R29 U: it buys dips when R10a has just left, so it re-adds risk at the wrong time.
- The second unit (PZ vs P100) changes little. Recorded as failed; no other levels or stops are tried.
