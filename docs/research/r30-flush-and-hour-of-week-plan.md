# R30: long after a long flush (OI) and hour-of-week seasonality (pre-declared)

Written 2026-12-19, before any R30 backtest was run. Note picked two ideas from the lists "BTC
Rule-Based Trading Plans v3" (Plan A Setup 1) and "v4" (Plan A) and approved ("โอเค งั้นเอาแค่สองตัว
นั้นพอ") one run each with the middle parameter values, no tuning. C2 (2026-01 → 10), ETH-2 and ETH
2026 are not loaded; the runner refuses any row dated 2026-01-01 or later.

## Part 1: Setup 1, long after a long flush (BTCUSDT USDⓈ-M perp)

Open interest is new to this project. Binance's public `metrics` files (5-minute OI) start
**2020-09-01**, so the windows are:
- **dev 2022-05-01 → 2026-01-01** (main test);
- **C1 part 2020-09-15 → 2022-01-01** (C1 is spent; the part before 2020-09 has no OI).

Data: perp 1h and 15m klines, funding, daily `metrics` files (all checked against `.CHECKSUM`).

Rules (the list's values: flush 3 ATR, OI −5%, funding ≤ 0.005%, nothing tuned):
- **Flush**, checked at each 1h close t: H = highest high of the last 4 hourly bars (t−3 … t);
  H − close(t) ≥ 3 × ATR14(1h) taken at the close before that window (so the flush does not inflate
  its own yardstick). **OI** at t's close is ≥ 5% below the highest 5-minute OI since the window
  began. **Funding**: the last settled rate ≤ 0.005%.
- The setup is then **armed for 4 hours**. L = lowest low since the window began (updated while armed).
- **Trigger**: the first 15m bar after arming whose close is above the previous 15m bar's high
  (the new low is the flush itself). Entry at the next 15m open.
- **SL** L − 0.3 × ATR; **TP1** L + 0.5 (H − L) for half; **TP2** L + 0.786 (H − L) for the rest; SL
  is not moved after TP1. **Time stop** 24 h (exit at the next 15m open). Checked on 15m bars; if a
  bar touches SL and a TP, SL counts first. A trade is skipped if entry ≥ TP1 or entry ≤ SL.
- **Size**: 1% of equity at risk (qty = 1% × E / (entry − SL)), notional capped at 1× equity. One
  trade at a time.
- **Costs**: taker 0.05% + slippage 0.05% per side (the list's numbers), funding paid or received at
  each 00/08/16 UTC while open. Daily loss cap 3% (no new entry that UTC day), kill switch at −15%
  from the equity peak.
- Also printed for information: the same trades at full 1× notional (shows the edge per trade
  without the 1% sizing, which R23 showed makes any sleeve look like cash).

**Pass (fixed now):** dev: ≥ 20 trades, profit factor ≥ 1.3, net > 0 after all costs; and C1 part:
net > 0 with profit factor ≥ 1.0.

## Part 2: hour-of-week seasonality (BTCUSDT spot, 1h, walk-forward)

The list's values: lookback 52 weeks, t-stat > 2.0, share of positive hours > 55%.
- Each Sunday 00:00 UTC, using only the previous 52 weeks of 1h bars: for each of the 168
  hour-of-week slots, the bar returns (close / open − 1), their mean, t = mean / (std / √n) and the
  share > 0. Selected slots: t > 2.0 and share > 55%. The selection holds for that week.
- Consecutive selected slots form one holding block (bought at the first slot's open, sold at the
  open of the first unselected slot). **Cost filter**: a block is kept only if the sum of its slots'
  mean returns is more than 2 × the round-trip cost.
- **Trend overlay**: half size when the previous daily close is below the daily EMA200.
- **Costs**: the project's spot costs, fee 0.10% + 2 bps per side (round trip 0.24%, so a block needs
  an expected return above 0.48%). Also printed: zero cost (does any gross edge exist?).
- Windows: **dev 2022-05-01 → 2026-01-01** and **C1 2020-04-15 → 2022-01-01**; hourly data from
  2019-04 so the first week already has 52 weeks behind it.

**Pass (fixed now):** dev net > 0 after costs and Sharpe ≥ 0.5, and C1 net > 0 after costs.

## Comparison

Both are reported beside R10a, 3a and BTC buy & hold (R15/R20 stored numbers; for the C1 part of
Part 1, R10a and B&H are cut from the stored C1 curves), with the daily-return correlation to R10a.
A pass makes a candidate for a sleeve next to R10a (Note's call); a fail is recorded and no other
parameter value is tried.

Runner: `research/spike/run_r30.py`; outputs `/mnt/project-files/r30-results/`.

## Result (run once 2026-12-19, `research/spike/run_r30.py`; outputs `/mnt/project-files/r30-results/`)

Data: 1,948 daily `metrics` files (2020-09-01 → 2025-12-31), all VERIFIED; 52 qualifying flush hours
in the whole span.

**Part 1, long after a long flush: fails.**

| window | sizing | trades | win | profit factor | net (per year) | Sharpe | max DD | corr. R10a |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| dev 2022-05 → 2025 | 1% risk (primary) | 12 | 67% | 1.71 | +2.2% (0.6%) | 0.41 | 1.2% | 0.01 |
| | full 1× (info) | 12 | 67% | 2.81 | +6.6% (1.7%) | 0.64 | 1.3% | 0.02 |
| C1 part 2020-09-15 → 2021 | 1% risk (primary) | 4 | 25% | 0.36 | −1.6% | −0.84 | 2.0% | 0.05 |
| | full 1× (info) | 4 | 25% | 0.12 | −7.5% | −1.41 | 7.5% | 0.02 |

Dev exits: 4 TP2, 5 time stops, 3 stop-losses. Dev passes on profit factor but has only 12 trades
(needed 20), and the C1 part loses. With three flushes a year the edge cannot be told from luck,
and at 1% risk it earns about 0.6% a year, cash-like next to R10a (+40%/yr, Sharpe 1.00) and 3a
(+41%/yr, 1.03).

**Part 2, hour-of-week seasonality: fails, no gross edge.**

| window | costs | net | Sharpe | max DD | hours held |
| --- | --- | --- | --- | --- | --- |
| dev 2022-05 → 2025 | 0.10% + 2 bps | −0.1% | −0.69 | 0.1% | 2 of 32,000 |
| | zero (info) | −3.6% | −0.13 | 21.1% | 960 |
| C1 2020-04-15 → 2021 | 0.10% + 2 bps | −2.0% | −0.89 | 2.1% | 4 |
| | zero (info) | −2.6% | −0.11 | 19.2% | 513 |

Each week about 5 of 168 slots pass t > 2 and win > 55%, the count expected from noise alone
(≈ 2.5% false positives). With costs the 0.48% block filter drops almost every block; with zero
costs the selected hours still lose. BTC's hour-of-week pattern did not repeat from one year to the next.

Recorded as failed; no other parameter value is tried.
