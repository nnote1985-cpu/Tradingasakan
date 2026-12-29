# C2 confirmation of R10a and 3a (pre-declared, criteria approved)

Written 2026-12-29, **before any backtest has been scored on 2026**. On 2026-12-29 Note agreed ("โอเค") to the plan of testing R10a and 3a on
the 2026 data after 2027-01-11. C2 can be used once; this document fixes everything before that run. **Note approved the criteria
on 2026-12-29 ("ใช้เกณฑ์นี้").** Nothing below changes after this line was written.

## What is already known about 2026

- No backtest has scored BTC or ETH 2026 (`results-register.md`: R7–R32 all mark C2 / ETH 2026 unused). R7's downloader
  (2026-10-16) fetched BTC perp files up to 2026-09 for warm-up convenience, but no run simulated or reported them.
- The forward paper books have seen part of the year: `pathA-r10a` since 2026-10-16 and `pathA-r10a-hedge` (3a) since
  2026-11-16 (daily reports in `/mnt/project-files/daily-reports/`). Their rules were frozen before they started
  (R10a 2026-10-16, 3a 2026-11-17), and no rule has been changed since, but the results from those dates on are not unseen.
- Everyone, including Note, has watched the 2026 market live. The rules were not tuned on it.

## Windows (fixed now)

| Name | Range (UTC, end exclusive) | Status | Role |
| --- | --- | --- | --- |
| **C2** | 2026-01-01 → 2026-10-01 | never simulated | **decides pass / fail** |
| C2-ext | 2026-10-01 → 2027-01-01 | partly seen by the paper books | reported, not deciding |
| 2026 full | 2026-01-01 → 2027-01-01 | both | reported, not deciding |

C2 keeps its original dates (R7 plan, 2026-10-16), which end before either paper book opened.
Warm-up only (not scored): BTCUSDT data from 2025-08-01 (already seen as development data), so SMA100 and the 7-day funding
mean are valid on 2026-01-01.

## Data

data.binance.vision: BTCUSDT spot daily and 1h klines, USDⓈ-M perp 1h klines and funding, monthly archives
2025-08 → 2026-12, every zip checked against its `.CHECKSUM`, into a fresh directory on the run date. If a month is
missing, the run stops and the gap is reported; no other source is mixed in.

## Strategies (frozen; code as on `main` when this plan is merged)

| | Rule | Simulator |
| --- | --- | --- |
| **R10a** | ±2% band latch on daily SMA100 × funding factor (0.5 when 7-day mean funding is hot), `run_r15.targets` → `r10a_w` | `funding_overlay_v3.simulate_weights`, spot fee 0.10% + 2 bps (as R21) |
| **3a** | R20 s = 1.0: spot = w + 0.5(1 − w), perp = −0.5(1 − w), w = R10a's weight | `run_r15.simulate`, spot 0.10% / perp 0.05% + 2 bps, funding at 00/08/16 UTC |
| B&H BTC | buy at the first open, hold | `run_r15.buy_and_hold` (spot fee) |

10,000 USDT each. The paper books' extra safety rules (25% HALT, 3a's 3×ATR perp stop) are not in the backtest, as in
R20; whether either would have fired is reported separately.

## Pass criteria on C2 (fixed now)

1. **R10a passes** if Sharpe(R10a) > Sharpe(B&H) **and** max DD(R10a) ≤ max DD(B&H).
2. **3a passes** if it passes rule 1 itself **and** Sharpe(3a) ≥ Sharpe(R10a) **and** max DD(3a) ≤ max DD(R10a) + 1 point.

Sharpe = daily log returns × √365. Net return is not part of the rule: a falling 2026 could make both strategies lose
money while beating B&H. If a strategy passes with net < 0, that is stated in the first line of the result.

Reported, not deciding: net and per-quarter returns, trades, fees, funding received (3a), days in / half / out,
costs ×2, the same numbers for C2-ext and full 2026, and for C2-ext a day-by-day comparison with the paper books
(differences explained, e.g. 1h fills, HALT, stop).

## Secondary: ETH 2026 (reported, not deciding)

The ETH split reserves ETH 2026 for this final check. The same two strategies with the same parameters run on ETHUSDT
over the same windows (warm-up from 2025-08, which is ETH-2 data: it is used only for warm-up and is not scored).
Read: "consistent" if the R10a/3a ranking against B&H matches BTC's. ETH-2 (2022–2025) stays unscored.

## Procedure

1. Note approves these criteria. Plan merged to `main`.
2. The runner `research/spike/run_c2.py` is written and committed (checked first on 2025 dev data, where it must
   reproduce R20 / R21-style numbers for the overlap), still without 2026 data.
3. On or after **2027-01-11**: download, run once, commit the result into this file and `results-register.md`.
4. No rule change and no re-run on C2 after that, whatever the result.

## Runner check (2026-12-29, before any 2026 file)

`run_c2.py check` on 2025 only (warm-up from 2024-08, dev data): R10a +5.4% / DD 21.7% / Sharpe 0.20, 3a +6.5% / 21.4% /
0.24, B&H −6.4% / 32.0% / −0.16. The stored R20 dev curve gives 3a +6.6% for 2025; the small gap comes from the different
start (fresh latch and first fills in 2025 instead of a book running since 2022). The c2 stage refuses to run before
2027-01-11 or a second time.

## What follows

- **Both pass** → 3a (or R10a, if only it passes) becomes the candidate for real-money preparation. That still needs
  LIVE mode built and security-checked, a portfolio-level risk limit and slippage measurement, and Note's own go-ahead.
  Nothing switches to real money from this test alone.
- **R10a fails** → recorded as "confirmed on C1, failed C2". No unseen BTC history remains; further evidence comes only
  from forward paper books (and ETH-2 for a new rule version).
- Running paper books and bots are not changed by this test.
