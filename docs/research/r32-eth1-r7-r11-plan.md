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

## Result (run once 2026-12-29 at f9bf663, `/mnt/project-files/r32-results/`)

ETH-1F 2020-04-15 → 2022-01-01, 10,000 USDT. Data: 24 perp months, all checksum-verified, nothing from 2022 loaded.

| Run | Net | Per year | Max DD | Sharpe | Q ≥ 0 | 2020 / 2021 |
| --- | --- | --- | --- | --- | --- | --- |
| R7 L/S 1x | +63% | +33% | 83% | 0.27 | 3/7 | +75% / −7% |
| R11 L/S band 1x | +195% | +88% | 79% | 0.59 | 4/7 | +109% / +41% |
| [R21] R15 F1 gated L/S 1x | +314% | +129% | 64% | 1.08 | 5/7 | +165% / +56% |
| [R21] Spot R10a | +635% | +220% | 55% | 1.54 | 6/7 | +202% / +143% |
| [R21] 3a mixed hedge | +704% | +237% | 55% | 1.60 | 6/7 | +208% / +161% |
| B&H ETH | +2,218% | +525% | 57% | 1.88 | 7/7 | +365% / +399% |

R7: 29 opens, 553 days long / 73 short, fees 505, funding paid 16,991, log return long days +1.63, short days −1.14.
R11: 15 opens, 559 / 67, fees 359, funding paid 21,464, long days +1.96, short days −0.88. No liquidation.
Both drawdowns come from 2021: long through the May crash, then a short on 2021-05-24 at 2,096 closed the next day at 2,650
(ETH +26% in a day), then more wrong-way shorts in June–July (R11 trough 2021-08-03, R7 trough 2021-12-28).

## Verdict

- R7 rule (net > 0 and Sharpe > B&H): **R7 fails, R11 fails** (0.27 and 0.59 vs 1.88).
- R11 better than R7: **yes** (Sharpe 0.59 > 0.27, DD 79% ≤ 83%).
- **The ranking matches BTC C1**: R11 > R7, both far below B&H and below spot R10a / 3a. On ETH the gap is wider and the
  drawdowns are much deeper (79–83% vs BTC 35–46%): shorting below SMA100 lost money on ETH and full-notional perp longs paid
  heavy 2021 funding. Nothing here argues for R7/R11 over 3a or R10a. ETH-2, ETH 2026 and BTC C2 stay unused.
