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
