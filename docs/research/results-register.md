# ทะเบียนผลวิจัย Phase 0.5 (ตรวจซ้ำได้)

เขียน 2026-10-15 ตามข้อตรวจของ Note ทุกตัวเลขในหน้านี้คัดจากไฟล์ `report.json`
ของแต่ละการทดลองใน `/mnt/project-files/` ไม่ได้รันใหม่ ยกเว้นที่ระบุว่า "คำนวณเพิ่ม"

## ชื่อเรียก

ชื่อ v1/v2/v3 ในงานวิจัยไม่ใช่ v1/v2/v3 ของ roadmap ใน buildplan (§16) จากนี้ใช้รหัส R ด้านล่าง
ชื่อเดิมยังอยู่ในชื่อไฟล์และโค้ดเพื่อให้ commit เดิมตรวจซ้ำได้

| รหัสวิจัย | ชื่อเดิมในไฟล์ | กฎ | สินทรัพย์ |
| --- | --- | --- | --- |
| R1 | `trend_breakout_v1` (v1) | breakout 1h, TP 2R, time exit 24h, เสี่ยง 0.5%/เทรด | BTCUSDT perp |
| R2 | `trend_donchian_4h_v1_1` (v1.1) | Donchian 4h 20/10 ไม่มี TP | BTC+ETH+SOL perp |
| R3 | `trend_regime_v2` (v2) | ถือเต็มเมื่อปิดเหนือ SMA100 ไม่งั้นถือเงินสด | BTC+ETH+SOL พอร์ตแบบ spot (เงินสด+เหรียญ, ค่าธรรมเนียม spot, ไม่คิด funding) แต่ใช้ราคา perp เป็นตัวแทน |
| R4 | `funding_overlay_v3` (v3) | ถือ BTC ลดเหลือ 50% เมื่อ funding เฉลี่ย 7 วัน > 0.09%/วัน | BTC พอร์ตแบบ spot ใช้ราคา perp เป็นตัวแทน |
| R5 | `pathA-v1` | R3 บน BTC × R4 (น้ำหนัก = trend × funding) | BTC พอร์ตแบบ spot ใช้ราคา perp เป็นตัวแทน |
| R6a / R6b | `run_r6.py` | สัญญาณ v1 เฉพาะ LONG, ไม่มี TP/time exit, ออกด้วย stop / trend exit / channel exit 10 แท่ง 4h; R6a เสี่ยง 0.5%, R6b ใช้เงินทั้งหมด | BTCUSDT **spot** (ราคา spot จริง) |
| R8a / R8b | `run_r8.py` | path A × 0.5 when bid depth within 2% is in its trailing-90-day bottom 20% (R8a), and also 7-day OI change in its top 20% (R8b) | BTC spot model, perp prices, Binance bookDepth + metrics |
| R9a / R9b | `run_r9.py` | path A × 0.5 when 30-day realised vol > 80%/yr (R9a); path A × min(1, trailing-1y median vol / vol) floored to 0.25 steps (R9b) | BTC spot model, perp prices |
| R10a / R10b | `run_r10.py` | path A with a sticky trend state: in above SMA100 × 1.02, out below × 0.98 (R10a); in/out after 3 closes above/below SMA100 (R10b) | BTC spot model, perp prices |
| R11 | `run_r11.py` | R7 long/short with a sticky side: long above SMA100 × 1.02, short below × 0.98 | BTCUSDT **perp**, 1x, funding |
| R12 | `run_r12.py` | R10a weight × R9b vol scale | BTC spot model, perp prices |
| R7 | `run_r7.py` | long เมื่อปิดเหนือ SMA100 รายวัน, short เมื่อต่ำกว่า, 1x, คิด funding | BTCUSDT **perp** |

`pathA-v1` ยังเป็นชื่อของพอร์ตจำลองที่ตรึงไว้ เปลี่ยนไม่ได้โดยไม่เปิดพอร์ตใหม่

## ช่วงข้อมูล

แหล่งข้อมูล: [data.binance.vision](https://data.binance.vision/data/futures/um) USD-M futures
(kline 1h/1m และ funding) ไฟล์ zip ทุกไฟล์ตรวจ SHA256 กับ `.CHECKSUM` แล้ว
(`data/binance_um*/manifest.json`, สถานะ VERIFIED) ขอบเขตที่โหลด 2022-01-01 → 2025-12-31

ช่วงแบ่งจาก `configs/spike.json` (50/25/25 หลังตัด warm-up 2,400 ชั่วโมง) แบบ `[เริ่ม, สิ้นสุด)` เวลา UTC:

| ช่วง | เริ่ม | สิ้นสุด (ไม่รวม) | วัน |
| --- | --- | --- | --- |
| development | 2022-04-12 | 2024-02-20 | 679 |
| validation | 2024-02-20 | 2025-01-25 | 340 |
| holdout | 2025-01-25 | 2026-01-01 | 341 |

holdout จึงเป็น **25 ม.ค. → 31 ธ.ค. 2025** ไม่ใช่ทั้งปี 2025

## ผลแต่ละการทดลอง

ค่าที่ต้นทุนตั้งต้นของแต่ละการทดลอง Sharpe = ผลตอบแทนรายวัน × √365, DD = drawdown สูงสุดจากราคาปิดรายวัน
R1 ใช้ fill แบบ conservative/absorbing ส่วน R2 ใช้ record_only ตามตารางหลักในเอกสารแผนของแต่ละตัว

| รหัส | ช่วง | เงินตั้งต้น | ต้นทุน | Net | Sharpe | Max DD | B&H net / Sharpe / DD | เทรด | Exposure |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| R1 | dev | 10,000 USDT | taker 0.05% + slip 2 bps (stop 5 bps) + funding | −4.8% | −0.77 | 7.9% | +31.0% / 0.26 / 62.0% | 79 | อยู่ในตลาด 6.2% ของเวลา ขนาดเฉลี่ย 21% ของ equity |
| R1 | val | 10,000 USDT | เหมือนกัน | −1.4% | −0.22 | 4.8% | +102.7% / 1.41 / 26.3% | 148 | 22.9% ของเวลา ขนาด 30% ของ equity |
| R2 | dev | 30,000 USDT (3 เหรียญ) | เหมือน R1 | +11.2% | 1.22 | 4.4% | EW B&H +11.1% / 0.09 / 71.9% | 177 | ไม่ได้บันทึก ¹ |
| R2 | val | 30,000 USDT | เหมือน R1 | −0.4% | −0.10 | 3.7% | EW B&H +78.9% / 1.01 / 34.3% | 99 | ไม่ได้บันทึก ¹ |
| R3 | dev | 30,000 USDT | spot 0.10% + 2 bps | +47.5% | 0.56 | 34.7% | EW B&H +13.9% / 0.11 / 72.0% | ไม่ได้บันทึก | ไม่ได้บันทึก |
| R3 | val | 30,000 USDT | spot 0.10% + 2 bps | +8.0% | 0.18 | 45.5% | EW B&H +80.2% / 1.02 / 34.2% | ไม่ได้บันทึก | ไม่ได้บันทึก |
| R4 | dev | 10,000 USDT | spot 0.10% + 2 bps | +28.0% | 0.25 | 62.0% | +31.0% / 0.27 / 62.0% | 8 | ลดน้ำหนัก 0.9% ของวัน |
| R4 | val | 10,000 USDT | spot 0.10% + 2 bps | +109.5% | 1.58 | 24.8% | +102.0% / 1.43 / 26.3% | 22 | ลดน้ำหนัก 5.6% ของวัน |
| R5 | dev+val | 10,000 USDT | spot 0.10% + 2 bps | +188.6% | ไม่ได้บันทึก | 35.1% | +165.0% / ไม่ได้บันทึก / 62.0% | 65 | ไม่อยู่ใน BTC 42.7% ของวัน |
| R5 | holdout | 10,000 USDT | spot 0.10% + 2 bps | −6.9% | −0.32 | 18.0% | −16.5% / −0.47 / 32.0% | 20 | ไม่อยู่ใน BTC 49.3% ของวัน ไม่เคยถือ 50% |
| R6a | dev (2022-04-12 → 2026-01-01, spot) | 10,000 USDT | spot 0.10% + 2 bps (stop 5 bps) | +10.3% | 0.31 | 13.9% | +121.5% / 0.42 / 62.0% | 156 | อยู่ในตลาด 25% ของเวลา |
| R6b | dev (เดียวกัน) | 10,000 USDT | เหมือนกัน | +9.3% | 0.09 | 41.8% | +121.5% / 0.42 / 62.0% | 156 | อยู่ในตลาด 25% ของเวลา |

¹ R1 และ R2 เสี่ยง 0.5% ต่อเทรด จึงถือเฉลี่ยราว 5% ของ equity ตลอดช่วง (`docs/research/v1.1-plan.md`)
ค่า "ไม่ได้บันทึก" คำนวณเพิ่มได้จาก commit เดิม แต่ยังไม่ได้ทำ

## วิธีคำนวณ B&H ช่วง holdout (−16.5%)

- ซื้อ BTCUSDT ที่ราคาเปิด 2025-01-25 00:00 UTC = **104,808.0** เสียค่าธรรมเนียม 0.10% และ slippage 2 bps
- ถือถึงราคาปิด 2025-12-31 23:00 UTC = **87,608.2** (ราคาเปลี่ยน −16.4%)
- equity 10,000 → 8,348.89 USDT = **−16.5%** (`pathA-holdout/equity_buy_and_hold.csv`)
- ถ้านับทั้งปีปฏิทิน 2025 (เปิด 1 ม.ค. 93,548.8) ราคาเปลี่ยนแค่ −6.4% ตัวเลข −16.5% จึงใช้เทียบได้เฉพาะช่วง holdout นี้
- ใช้ราคา perpetual แทน spot และไม่ได้คิด funding ใน B&H

## ตลาดที่จำลอง และข้อจำกัดของราคาตัวแทน (R3–R5 และพอร์ตจำลอง pathA-v1)

| ส่วน | ข้อมูลที่ใช้ |
| --- | --- |
| พอร์ตที่จำลอง | **Spot**: ถือเงินสด USDT + BTC, ไม่มี leverage, ไม่จ่าย/รับ funding, ค่าธรรมเนียม 0.10% + 2 bps |
| สัญญาณ | ราคาปิดรายวันของ BTCUSDT perpetual (USD-M) และ funding ของ perpetual |
| ราคา fill, mark-to-market, B&H | **ราคา perpetual เป็นตัวแทนราคา spot** (holdout: แท่งรายวันจาก 1h perp; พอร์ตจำลอง: ราคาเปิด 1h และราคาปิดรายวันของ perp) |

ผลวัดผลกระทบ (`research/spike/check_pathA_data.py`, ผลที่ `/mnt/project-files/pathA-data-checks/report.json`):
basis ราคาปิดรายวัน perp/spot − 1 ช่วง holdout เฉลี่ย −0.044% สูงสุด 0.069% (341 วัน), ต.ค. 2026 เฉลี่ย −0.053%
เมื่อรัน holdout ใหม่ด้วยน้ำหนักเดิมแต่ใช้แท่ง spot สำหรับ fill/mark/B&H: R5 net −6.93% (เดิม −6.90%),
Sharpe −0.32, DD 18.0%; B&H −16.52% (เดิม −16.51%) ผลแบบใช้ราคา perp ยังคงอยู่ ไม่ถูกแทนที่ ข้อสรุปไม่เปลี่ยน

## ผลแต่ละข้อเทียบเกณฑ์ (แยก 3 กรณี)

ใช้เกณฑ์เดียวกันทุกแถว (เกณฑ์ของ Note): ทำกำไรสุทธิ = net > 0, เหนือ benchmark = Sharpe สูงกว่า B&H
หรือ DD ไม่เกินครึ่งของ B&H ผ่านทั้งสองข้อจึงนับว่า "ผ่าน" R1 และ R2 เคยประกาศเกณฑ์ของตัวเองไว้ต่างจากนี้
(ดูเอกสารแผน) ตารางนี้จึงเป็นการอ่านย้อนด้วยเกณฑ์ปัจจุบัน

| รหัส | ช่วง | ทำกำไรสุทธิ | เหนือ benchmark | หลักฐานพอหรือไม่ |
| --- | --- | --- | --- | --- |
| R1 | dev | ไม่ผ่าน | ผ่านด้าน DD เท่านั้น ² | ไม่พอ |
| R1 | val | ไม่ผ่าน | ผ่านด้าน DD เท่านั้น ² | ไม่พอ |
| R2 | dev | ผ่าน | ผ่าน (Sharpe และ DD) | ไม่พอ: กำไรมาจาก 3 เทรดใหญ่ |
| R2 | val | ไม่ผ่าน | ผ่านด้าน DD เท่านั้น ² | ไม่พอ |
| R3 | dev | ผ่าน | ผ่าน (Sharpe และ DD) | ไม่พอ |
| R3 | val | ผ่าน | ไม่ผ่าน | ไม่พอ |
| R4 | dev | ผ่าน | ไม่ผ่าน | ไม่พอ |
| R4 | val | ผ่าน | ผ่าน (Sharpe) | ไม่พอ |
| R6a/R6b | dev | ผ่าน | **ไม่ผ่าน** (Sharpe 0.31 และ 0.09 < 0.42) ³ | ไม่ผ่านตามเกณฑ์ที่ประกาศไว้ จึงไม่ได้ใช้ข้อมูลยืนยัน C1 (2018–2021) และ C2 (ม.ค.–ก.ย. 2026) |
| R7 | dev | ผ่าน | ผ่านแบบเฉียด (Sharpe 0.43 > 0.42); ฝั่ง short ขาดทุน | ไม่พอ: Note เลือกไม่ใช้ข้อมูลยืนยัน C1 (perp 2020-04→2021) และ C2 (2026) (`docs/research/r7-futures-longshort-plan.md`) |
| R5 | holdout | **ไม่ผ่าน** (−6.9%) | **ผ่าน** ด้าน Sharpe (−0.32 > −0.47); DD 18.0% ไม่ถึงครึ่งของ 32.0% | **ไม่พอ**: ปีเดียว power ราว 46% และกฎที่ไม่มีฝีมือผ่านได้ราว 29% |

³ R6 ใช้เกณฑ์เข้มกว่า: ต้อง Sharpe สูงกว่า B&H เท่านั้น ไม่ใช้ทางเลือก DD (`docs/research/r6-v1-spot-plan.md`) 113 จาก 156 เทรดออกที่ stop 2×ATR(1h)

² กลยุทธ์ที่ถือแค่ส่วนน้อยของ equity ผ่านเกณฑ์ DD ได้ง่ายโดยไม่ต้องมีฝีมือ เกณฑ์นี้ควรทบทวนก่อนใช้กับ R1/R2 แบบเดิม

สรุปที่ใช้: **ยังไม่พบหลักฐานเพียงพอว่ากลยุทธ์ที่ทดลองในข้อมูลและเงื่อนไขชุดนี้เหนือกว่า Buy & Hold**
R5 ขาดทุนน้อยกว่า B&H ในช่วงตลาดลง ซึ่งน่าสนใจด้านลดความเสียหาย แต่ยังไม่ใช่หลักฐานว่าทำกำไรได้
ไม่มีการทดลองไหนใช้ AI จึงสรุปเรื่อง AI ไม่ได้

## ตรวจซ้ำ

| รหัส | commit ที่บันทึกผล | คำสั่ง (จาก repo root) | ผลลัพธ์ |
| --- | --- | --- | --- |
| R1 | ab63a19 | `uv run python research/spike/run_backtest.py` | `/mnt/project-files/phase-0.5-results/` |
| R2 | bf94919 | `uv run python research/spike/run_v11.py` | `/mnt/project-files/v1.1-results/` |
| R3 | 32355b1 | `uv run python research/spike/run_v2.py` | `/mnt/project-files/v2-results/` |
| R4 | 6800dec | `uv run python research/spike/run_v3.py` | `/mnt/project-files/v3-results/` |
| R5 power | b0de161 | `uv run python research/spike/run_pathA_power.py` | `/mnt/project-files/pathA-power/` |
| R6 dev | 2cdeb01 | `PYTHONPATH=research/spike uv run python research/spike/run_r6.py development` | `/mnt/project-files/r6-results/` |
| R7 dev | f64ef00 | `PYTHONPATH=research/spike uv run python research/spike/run_r7.py development` | `/mnt/project-files/r7-results/` |
| R5 holdout | d4f77a7 (กฎจาก 42920ba) | `PYTHONPATH=<worktree ของ frozen/pathA-v1>/backend/src:research/spike uv run python research/spike/run_pathA_holdout.py` | `/mnt/project-files/pathA-holdout/` |

ข้อมูลโหลดด้วย `uv run python research/spike/download_data.py` (ต้องใช้ environment ที่อนุญาต data.binance.vision)
hash ของไฟล์ parquet ที่ใช้ (sha256):

| ไฟล์ | sha256 |
| --- | --- |
| BTCUSDT_1h.parquet | f317d97a6d27ff85accd4cdfed4b56aef1dbadaa0c1e356fb9c994c60d7076ab |
| BTCUSDT_1m.parquet | 28000dd9d6c0f6027025b78f1aa5a272b81e3e70023e79da76570ee9815e3a68 |
| BTCUSDT_funding.parquet | db064ef66f3e7f4ffa16d96015bce2a60b8f54b07cc4dcc68c34f6425b36e93e |
| ETHUSDT_1h.parquet | 5090bd5cb76b11511542f075a64d3e82bfaf3732917fc731a4100dc0a8aebda7 |
| SOLUSDT_1h.parquet | 1d03cf2a0075a9ab057db52f07be22da117b1dccee2f65309c26cb7929bf7b0a |

hash ของ parquet อาจเปลี่ยนตามเวอร์ชัน pyarrow ส่วน hash ของไฟล์ zip ต้นทางอยู่ใน `manifest.json` และไม่เปลี่ยน

## บันทึกการใช้ holdout

- ข้อมูล: BTCUSDT kline 1h และ funding ช่วง 2025-01-25 → 2025-12-31 (ไฟล์ข้างบน)
- ก่อนวันที่ 2026-10-15 08:57 UTC ไฟล์ช่วงนี้ถูกดาวน์โหลดและโหลดเข้าหน่วยความจำ (จำเป็นต่อการหาจุดแบ่ง)
  แต่ไม่มีสคริปต์ไหนจำลองผลกลยุทธ์บนช่วงนี้ ทุกรายงานก่อนหน้ามี `holdout_simulated: false`
- ครั้งแรกที่จำลองผล: **2026-10-15 08:57 UTC** commit d4f77a7 กฎ pathA-v1 (42920ba) อนุมัติโดย Note
- จากนี้ช่วงนี้ **ใช้พัฒนาต่อได้ แต่ห้ามเรียกว่าข้อมูลยืนยันที่ไม่เคยเห็น** ข้อมูลยืนยันใหม่ต้องเป็นข้อมูลหลัง 2025-12-31 ที่ยังไม่ได้ใช้ หรือข้อมูล forward

## R8 (2026-10-16, docs/research/r8-depth-oi-filter-plan.md)

2023-04-01 → 2026-01-01, spot 0.10% + 2 bps: path A +103.3% / Sharpe 0.75 / DD 35.1%; R8a +55.9% / 0.50 / 33.0%
(280 trades); R8b +84.1% / 0.66 / 34.3% (134 trades); B&H +207.5% / 0.90 / 32.0%. Both fail (Sharpe below path A).
Window overlaps data path A was built on; C2 not used.

## R9 (2026-10-16, docs/research/r9-volatility-filter-plan.md)

2022-07-01 → 2026-01-01, spot 0.10% + 2 bps: path A +176.5% / Sharpe 0.84 / DD 35.1% (82 trades); R9a +172.3% / 0.84 / 35.1%
(92 trades, 9 days cut); R9b +142.1% / 0.83 / 26.8% (362 trades); B&H +339.2% / 0.88 / 35.4%. Both fail (Sharpe below
path A). R9b cut max DD by 8.3 points at nearly the same Sharpe. Window overlaps data path A was built on; C2 not used.

## R10 (2026-10-16, docs/research/r10-trend-hysteresis-plan.md)

2022-05-01 → 2026-01-01, spot 0.10% + 2 bps: path A +176.5% / Sharpe 0.82 / DD 35.1% (82 trades); R10a band +244.8% / 1.00 /
26.0% (48 trades); R10b confirm +135.1% / 0.67 / 39.0% (52 trades); B&H +132.6% / 0.46 / 60.3%. **R10a passes, R10b fails.**
Window fully seen before and the idea came from the 2025 analysis: R10a is a candidate for C1/C2 confirmation, not evidence.

## R11 (2026-10-16, docs/research/r11-futures-band-plan.md)

2022-04-12 → 2026-01-01, perp 1x, taker 0.05% + 2 bps, funding: R7 +103.4% / Sharpe 0.43 / DD 55.0% (57 flips, reproduced);
R11 +221.0% / 0.71 / 39.4% (21 flips); B&H +121.5% / 0.42 / 62.0%. **R11 passes.** Short days turned positive (+0.148 log vs
−0.078). Window seen before and band idea came from the 2025 analysis: candidate only; C1/C2 unspent.

## R12 (2026-10-16, docs/research/r12-band-voltarget-plan.md)

2022-07-01 → 2026-01-01, spot 0.10% + 2 bps: R10a +244.8% / Sharpe 1.02 / DD 26.0% (48 trades); R12 +182.8% / 0.97 / 21.7%
(331 trades); B&H +339.2% / 0.88 / 35.4%. **R12 fails** (Sharpe below R10a; DD cut 4.3 points, short of the declared 5).
Vol sizing helped only the high-vol 2024 drawdown; the low-vol sideways drawdowns of 2023 and 2025 are unchanged.

## C1 confirmation of R10a and R11 (2026-10-16, docs/research/c1-confirm-band-plan.md) — C1 SPENT

2020-04-15 → 2022-01-01 (never simulated before): path A +347.8% / Sharpe 1.76 / DD 27.4%; **R10a +443.0% / 1.93 / 23.2%
(confirmed)**; R7 +123.1% / 0.66 / 46.4%; **R11 +246.9% / 0.99 / 34.8% (confirmed vs R7, but below B&H)**; B&H +572.4% / 1.53 /
53.2%. R10a also meets Note's objective vs B&H on C1. C2 (2026-01 → 2026-10) is the only unseen historical set left.

## Intraday risk of R7 / R11 (2026-10-17, docs/research/intraday-risk-plan.md) — measurement, dev data only

2022-04-12 → 2026-01-01, 1h bars: max DD at daily closes vs worst intrabar R7 55.0% → 56.0%, R11 39.4% → 42.1%; worst
drop within a day 16.6% / 18.3%; liquidation never close at 1x. The 25% `spot.v1` HALT would trip in mid-2023 on both
(R7 +103% → +50–54%, R11 +221% → +41–53%); hourly checking holds it near 25%, daily let R11 reach 32.6%. Stop grid
5–25% from entry: only 25% (never fires) is harmless. No candidate; C2 unspent.

## R13 open-source EA screen (2026-11-11, docs/research/r13-open-source-ea-screen-plan.md) — dev data only

8 MQL5 EAs from logiccrafterdz/argus (MIT) ported to closed-bar Python, 2022-05-01 → 2026-01-01, BTC spot long/flat, 1% risk
per trade, fee 0.10% + 2 bps, SL/TP on 1m bars. Only **E1 Donchian_Breakout (H4)** passes: +34.0% / Sharpe 1.35 / DD 4.4%
(65 trades, costs ×2 +29.5%, profit mostly 2023; full 1× exposure +163.5% / 0.99 / 23.6%). E2 +9.0% / 0.26, E8 +5.5% / 0.24;
E3–E7 lose (−16% to −88%), mostly from fees on H1 tight-stop trading. R10a in the same run +244.8% / 1.00 / 26.0%.
Finalist E1 only; C2 unspent.

## R15 futures search (2026-11-17, docs/research/r15-futures-search-plan.md) — dev + C1 (second screen), C2 unused

Eight pre-declared daily-decision runs. dev 2022-05 → 2025 / C1 2020-04 → 2021 (Sharpe, max DD): R10a 1.00 / 26.0%, 1.93 / 23.2%;
B&H 0.46 / 60.2%, 1.54 / 53.1%. F1 gated long/short 1x 0.74 / 38.9%, 0.99 / 48.2% (2x DD 65% / 75%, 3x liquidated on C1);
F4 TSMOM 1x 0.55 / 38.4%, 1.28 / 17.9%; **F2 carry passes** (+3.3%/yr dev, DD 0.4%); **F3 R10a + carry on idle cash passes**
(+251.6% / 1.01 / 25.6%, +489.4% / 2.02 / 22.8%), a small gain over R10a. No directional perp strategy beats R10a.

## R16 hourly-signal futures systems (2026-11-17, docs/research/r16-hourly-signal-systems-plan.md) — dev + C1, C2 unused

A Trend Pullback, B Breakout (48h channel), C Adaptive (ADX regime: breakout / Bollinger MR); each overnight and intraday-only;
perp 1x long+short, hourly signal check. **All six lose on both windows** (dev −15% to −94%, C1 −21% to −83%). Even with zero
costs only A-O/B are positive on dev and all are negative on C1: no gross edge.

## R17 short sleeve with risk rules (2026-11-17, docs/research/r17-short-sleeve-plan.md) — dev + C1, C2 unused

Short only below a falling SMA200 while R10a is in cash; sell-the-rally / 10-day breakdown; exchange-side SL 1.5×ATR / TP 2×ATR,
1% risk sizing, 10-day time stop, daily 3% and total 10% caps. Dev 2022-08 → 2025: 16 trades, sleeve −2.3% of equity, R10a+sleeve
Sharpe 1.01 vs 1.03. C1: no regime days, zero trades. **Fails.** Risk rules held losses to ≤ ~1% per trade.

## R18 SL/TP on R10a long, perp (2026-11-17, docs/research/r18-r10a-sl-tp-plan.md) — dev + C1, C2 unused

5 exits (none, trail, TP 2R, TP 3R, half 2R + trail; SL 3×ATR) × 1x / 2x / 2% risk. None beats R10a. Trailing worst; TP 3R
≈ no-TP (dev 0.54 vs 0.78, C1 1.42 vs 1.24); 2x doubles DD; 2% risk → DD 4–7%, returns +9–31%. No liquidation.

## R19 carry base (2026-11-17, docs/research/r19-carry-base-plan.md) — dev + C1, C2 unused

Long spot + short perp, same qty. K0 always on: dev +3.8%/yr, DD 0.2%, 15/15 quarters ≥ 0; C1 +16.3%/yr, 7/7. K1 filter and
K2 (3x perp leg) also pass (14/15, 7/7). All pass the base acceptance (≥80% quarters ≥ 0, DD ≤ 10%). Yield is cash-like in calm years.

## R20 layer 1 = R10a on carry base (2026-11-17, docs/research/r20-layer1-r10a-plan.md) — dev + C1, C2 unused

s = 1.0 / 0.5 / 0.25 of R10a on top of K0 carry. Dev: +41% / 25% / 14% a year, DD 25.5% / 12.8% / 5.9%, 8–9 of 15 quarters ≥ 0.
C1: +181% / 87% / 46% a year. **Fails as declared**: Sharpe-above-base criterion is unreachable for any directional layer (design
error), and dev has 6–7 losing quarters. s = 0.25 keeps every layer quarter above −5%.

## R21 ETH-1 cross-asset check (2026-11-17, docs/research/r21-eth1-cross-asset-plan.md) — ETH-2 and 2026 unused

BTC rules unchanged on ETH. 2020-04 → 2021 (per year / DD / Sharpe): R10a +220% / 55% / 1.54; 3a hedge +237% / 55% / 1.60; futures
L/S +129% / 64% / 1.08; carry base +18% / 1% / 8.79 (7/7 quarters); B&H +525% / 57% / 1.89. 2018 → 2021 spot: R10a Sharpe 0.79 / DD 66%
vs B&H 0.58 / 90%. Ranking matches BTC; ETH drawdowns much deeper.

## R22 sharper hedge timing for 3a (2026-11-18, docs/research/r22-sharper-hedge-plan.md) — BTC dev + C1 only

H1 asymmetric exit, H2 SMA50 band, H3 two-stage, H4 drawdown hedge vs H0 (current R10a band). All worse than H0 on dev; H2 better
only on C1 (Sharpe 2.48 vs 2.02) with dev DD 29.3% vs 25.5% (overfitting pattern). H0 kept; ETH not run.

## R23 short-only perp, 1x vs 2x, daily vs hourly management (2026-11-18, docs/research/r23-short-only-plan.md) — BTC 2018–2025 + ETH-1

66 variants (band short, Donchian breakdown, pump fade, crowded-long fade; daily or hourly management). Under 1% risk sizing all
BTC variants ≈ cash (best +8.3% over 7.75 years). One passer (S3 pump fade p25, 6 trades, +2.9%) fails ETH-1 (−2.1%, 16 trades).
Full 1x/2x notional: mostly negative or halted after the 2018 bear; 2x worse than 1x in 62/66. **Fails.** ETH-2, 2026, C2 unused.

## R24 Note's 4H ADX/−DI regime + 1H EMA20 pullback short (2026-11-18, docs/research/r24-pullback-short-plan.md) — BTC only

TP 1.5R / 2R / 3R / 2R + regime exit, 1% risk, cap 1x / 2x. All 8 hit the 10% HALT in early 2019. Without HALT: −42% to −49%
over 2018–2025, ~65 trades a year; zero-cost still −9% to −21% (no gross edge). 2x ≈ 1x. **Fails.** ETH-2 unused.

## R27 F3 vs 3a, BTC/ETH rotation (2026-12-19, docs/research/r27-f3-and-btc-eth-rotation-plan.md) — C2, ETH-2, ETH 2026 unused

F3 (R15) vs 3a (R20 s = 1.0), stored curves: dev Sharpe 1.01 vs 1.03, C1 2.02 vs 2.02, daily correlation 0.99998 → F3 is 3a with a
funding filter; no separate book. Rotation (hold the band-in coin with the higher 90-day return, else cash), spot: W-A 2018-04 → 2020-04
Sharpe −0.03 / DD 62% vs BTC R10a 0.47 / 39%; C1 1.27 / 63% vs 1.71 / 30%; EW ½+½ R10a beats it too. **Fails** all three criteria.

## R28 R10a band on SMA50/100/200 at once (2026-12-19, docs/research/r28-sma-ensemble-plan.md) — dev + C1, C2 unused

Weight = funding factor × mean of three ±2% bands. Dev Sharpe 1.00 vs R10a 1.00, DD 27.5% vs 26.0%, 2025 −1% vs +5%; C1 1.99 vs
1.93, DD 21.2% vs 23.2%. **Fails** the dev criteria (needed +0.05 Sharpe and no higher DD).

## R29 RSI2 uptrend dip (U) and bear-only bounce (B), spot (2026-12-19, docs/research/r29-rsi2-plan.md) — BTC 2018–2025 + ETH-1S

B (long only when close < falling SMA200, RSI2 ≤ 10, exit > SMA5 / 10 days / −10%): BTC full −42%, PF 0.84, 2018 −22%, 2022 −31%;
ETH-1S −22%. **Fails.** U (close > SMA200, RSI2 ≤ 10, exit > SMA5): alone PF 1.6, dev +46% Sharpe 0.58, but R10a + U / + B / + U + B all
below R10a on dev and W-A (e.g. dev 0.99 / DD 31.7% vs 1.01 / 21.6%). **Fails.**

## R30 long after long flush (OI) and hour-of-week seasonality (2026-12-19, docs/research/r30-flush-and-hour-of-week-plan.md) — dev + C1, C2 unused

Flush (3 ATR in 4h, OI −5%, funding ≤ 0.005%, 15m trigger, TP 0.5/0.786, 24h stop, 1% risk): dev 12 trades PF 1.71 +2.2%; C1 part
(OI from 2020-09) 4 trades PF 0.36 −1.6%. **Fails** (too few trades, C1 loses). Hour-of-week (52w walk-forward, t > 2, win > 55%):
~5 of 168 slots a week = noise; dev −0.1%, C1 −2.0% with costs, negative even at zero cost. **Fails.**

## R32 R7 and R11 on ETH-1F (2026-12-29, docs/research/r32-eth1-r7-r11-plan.md) — ETH-1 already used by R21; ETH-2, 2026, C2 unused

BTC params unchanged, 2020-04-15 → 2022-01-01: R7 +63% / Sharpe 0.27 / DD 83%; R11 +195% / 0.59 / 79%; B&H +2,218% / 1.88 / 57%
(R21 same window: R10a 1.54 / 55%, 3a 1.60 / 55%). Both fail R7's rule vs B&H; R11 beats R7. Short days lost (log −1.14 / −0.88),
funding paid 17k / 21k. Ranking matches BTC C1; ETH drawdowns about twice as deep.
