# R25: R10a with two decisions a day (12H) — plan

Written before any 12H result was computed. Question from Note (2026-11-29): would checking R10a twice a
day (00:00 and 12:00 UTC = 07:00 and 19:00 Bangkok) beat the daily original?

## Data and window

- BTCUSDT USDⓈ-M 1h klines + funding (data.binance.vision), the same inputs R10 used.
- **Development window only**: 2022-05-01 → 2026-01-01. C1 (spent), C2 (2026-01→10, unspent),
  ETH-1/ETH-2/ETH 2026 are not touched.
- 12H bars: 00:00–12:00 and 12:00–24:00 UTC, valid only if all 12 hours are valid.

## Variants (fixed in advance, nothing tuned after)

| name | trend rule | checks |
|---|---|---|
| D_daily | R10a as frozen: daily close vs SMA100, enter > SMA·1.02, exit < SMA·0.98 | 1/day (00:00 UTC) |
| D_noon | same daily rule, but the "day" runs 12:00→12:00 UTC (phase check: how much is luck of the clock) | 1/day (12:00 UTC) |
| A_12h_sma200 | 12H close vs SMA200 of 12H closes (≈100 days), same ±2% band | 2/day |
| B_daily_sma_2x | SMA100 of the last 100 completed daily closes, compared with the price at each 12H close, same ±2% band | 2/day |
| buy_and_hold | 100% BTC | – |

All use the frozen funding overlay: half size while the 7-day mean funding per day > 0.09%, using the
value known at the last completed UTC day. Weight decided at a bar's close is traded at the next bar's open.
Costs: spot fee 0.10%/side + 2 bps slippage (base) and 2× (0.20% + 4 bps).

Sensitivity only (reported, never used to pick): A with SMA180 and SMA220.

## Verdict rule

A 12H variant (A or B) "beats daily" only if, at base costs **and** at 2× costs:
1. Sharpe > D_daily Sharpe, and
2. max drawdown ≤ D_daily max DD + 2 pp, and
3. Sharpe ≥ D_daily Sharpe in at least 3 of the 4 calendar slices (2022 May–Dec, 2023, 2024, 2025),
4. and the gap over D_daily is larger than the D_daily vs D_noon gap (otherwise it is within clock noise).

If neither passes, the daily rule stays. A pass would only justify a paper book, never a live switch, and
any later confirmation would need a fresh, unspent window with Note's separate OK.

## Result (2026-11-29, run after this plan was committed in 2b42ff6)

Results: /mnt/project-files/r25-results/report.json. Cross-check: the 12H simulator reproduces the frozen daily simulator
for D_daily (Sharpe 0.997 vs 0.998, DD 26.0% both).

| variant | net | Sharpe | max DD | trades | trend switches | Sharpe 2022/23/24/25 |
|---|---|---|---|---|---|---|
| D_daily (R10a) | +244% | 1.00 | 26.0% | 73 | 20 | −1.52 / 1.59 / 1.61 / 0.21 |
| D_noon | +204% | 0.91 | 26.6% | 75 | 22 | −2.02 / 1.27 / 1.47 / 0.28 |
| A_12h_sma200 | +229% | 0.98 | 26.0% | 75 | 22 | −2.02 / 1.33 / 1.60 / 0.27 |
| B_daily_sma_2x | +233% | 0.99 | 26.0% | 75 | 22 | −1.73 / 1.33 / 1.60 / 0.27 |
| buy & hold | +133% | 0.46 | 60.3% | 1 | – | −1.88 / 2.15 / 1.50 / −0.16 |
| (sens) A SMA180 | +158% | 0.78 | 33.2% | 83 | 30 | |
| (sens) A SMA220 | +272% | 1.06 | 20.9% | 71 | 18 | |

Trades include the funding-overlay half-size rebalances. At 2× costs every row drops by ~0.02–0.03 Sharpe and the order is unchanged.

Verdict: neither A nor B beats daily (Sharpe lower, 1/4 years, gap −0.01 to −0.02 vs clock noise 0.08). Daily R10a stays.
The SMA220 sensitivity row looks better but SMA180 is much worse; picking it would repeat the R22 overfit pattern.
