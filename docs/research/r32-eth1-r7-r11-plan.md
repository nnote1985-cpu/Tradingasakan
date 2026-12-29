# R32: R7 and R11 on ETH, period ETH-1F (pre-declared)

Written 2026-12-29, before any R32 backtest was run. Note asked whether all four rules (3a, R10a, R7, R11) had been run on ETH
and then said "โอเค ลองรันหน่อย". R21 ran R10a, 3a and R15's gated long/short on ETH-1, but not R7 or R11. This fills in the
comparison. ETH-1 was already used by R21, so this is a consistency check, not fresh confirmation.

## Window and data

- **ETH-1F: 2020-04-15 → 2022-01-01**, the R21 futures window (same dates as BTC C1).
- ETHUSDT USDⓈ-M perp 1h klines and funding from data.binance.vision, 2020-01 → 2021-12 only, checksum-verified.
  No ETH file from 2022 onwards is downloaded (guard in the script). ETH-2 (2022–2025), ETH 2026 and BTC C2 stay unused.

## Rules (BTC parameters exactly, one run each, nothing tuned)

- **R7**: `run_r7.simulate` unchanged: daily SMA100, long above / short below, next-day open, 1x, taker 0.05% + 2 bps per side,
  daily funding, liquidation check, 10,000 USDT.
- **R11**: the same simulator with `run_r11.band_side` (flip long above SMA100 × 1.02, short below × 0.98).
- Benchmark inside the same code: `run_r7.buy_and_hold` (perp prices, 0.10% fee + 2 bps).

## Compared with (from `/mnt/project-files/r21-results/report.json`, not re-run)

Spot R10a, 3a mixed hedge, R15 F1 gated L/S 1x and ETH spot B&H on the same window.

## Read (fixed now)

- R7's own rule per run: net > 0 and Sharpe > B&H Sharpe.
- R11's rule: Sharpe(R11) > Sharpe(R7), max DD(R11) ≤ max DD(R7), net > 0.
- "Holds on ETH" if the ranking matches BTC C1 (c1-confirm-band-plan): R11 beats R7, both below B&H, and both below spot R10a / 3a.
- Reported: net, per year, max DD, Sharpe, quarters and years ≥ 0, flips, days long/short, fees, funding, long-day vs
  short-day log return, liquidation. Outputs in `/mnt/project-files/r32-results/`.

No rule changes follow from this run.
