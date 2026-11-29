# บอททดสอบระบบส่งคำสั่ง (SYS) บน Spot Testnet

เขียน 2026-11-29 หลัง Note ตกลงให้สร้างบอทที่ "ไม่ต้องสนกำไรขาดทุน แต่ซื้อขายตามสัญญาณเยอะขึ้นเพื่อดูการเข้าออก"
และเลือกใช้บัญชี Spot Testnet ใหม่ `SYS`

## 1. ทำไม

R10a กลับทิศประมาณทุก 2 เดือน BOT1 กับ DEFAULT จึงแทบไม่มีออเดอร์ และ gate P6 ผ่านโดยยกเว้นข้อ
"ยังไม่มีออเดอร์จริงสักไม้" บอทนี้มีไว้ให้ทางส่งคำสั่งทำงานหลายรอบต่อวัน เพื่อตรวจของจริง ไม่ใช่เพื่อหาเงิน

## 2. ใช้โค้ดเดียวกับ BOT1 แค่ไหน

| ส่วน | เหมือน BOT1 | ต่าง |
| --- | --- | --- |
| ตั้งค่าบนเว็บ, approve, hash, ConfiguredBot, revision switch, retire | ใช่ | template ใหม่ `tn-systest-sma-v1` |
| planner, `accept_intent`, outbox, gateway, executor, Guardian, reconcile, persist | ใช่ ไม่แก้สักบรรทัด | |
| state machine ตัดสินใจ | `TargetBot` เดิม | `PeriodBot` (subclass) ตัดสินใจทุกแท่ง 15 นาที แทนวันละครั้ง |
| ตารางคำตัดสิน | | `trading.exec_period_decisions` (ใหม่) key ด้วยเวลาเปิดแท่ง + เก็บ bid/ask ตอนวางแผนคำสั่ง |
| Telegram | warning / critical เหมือนเดิม | ข้อความ "ตัดสินใจแล้ว" กับ "เทรดแล้ว" ไปที่ log อย่างเดียว (ไม่งั้นวันละ ~100 ข้อความ) |

`TargetBot` แก้แค่ให้เปลี่ยนตารางคำตัดสิน ช่วงถามข้อมูลซ้ำ และช่องทางข้อความได้ ค่าเริ่มต้นเท่าเดิม เทส M3/M4
ของ BOT1 ผ่านทั้งหมดโดยไม่แก้

## 3. กฎของบอท

- แท่ง 15 นาที BTCUSDT Spot จาก Binance Mainnet (REST สาธารณะ ไม่ใช้ key)
- ถือ BTC 100% ของเงินบอทเมื่อ SMA5 > SMA20 ของราคาปิด ไม่งั้นถือ USDT (ปรับ fast 2–19, slow 20–200 ได้บนเว็บ)
- เงินบอท 20–500 USDT (แนะนำ 200) ขั้นต่ำต่อออเดอร์ของ exchange ประมาณ 5 USDT
- คาดว่าเข้าออกประมาณ 3–8 รอบต่อวัน อยู่ใต้เพดาน 20 ออเดอร์ซื้อต่อวันของ limits เดิม (ขายไม่ติดเพดาน)
- Testnet เท่านั้น: config ปฏิเสธ LIVE อยู่แล้ว และ worker ใช้ key ของบัญชี SYS

## 4. สิ่งที่วัด (`scripts/systest_report.py`)

ต่อทุกคำตัดสินที่ส่งคำสั่ง: สถานะสุดท้าย (ต้อง FILLED), ราคาที่ได้เทียบ ask (ซื้อ) หรือ bid (ขาย) ตอนวางแผน
เป็น bps, เวลาแท่งปิด → ตัดสินใจ → ส่งคำสั่ง → fill และรวม: ออเดอร์ค้าง (UNKNOWN/RECONCILING), ผล reconcile,
BTC ของ book จาก fills เทียบยอดในบัญชี Claude รัน SQL เดียวกันผ่าน Supabase ได้เอง Note ไม่ต้องรันก็ได้

## 5. Gate (รัน 48 ชั่วโมง)

- อย่างน้อย 20 fills, ทุกคำสั่งจบ FILLED หรือมีเหตุผลที่ถูกบันทึก, ไม่มีออเดอร์ค้าง, ไม่มี client order id ซ้ำ
- reconcile เป็น MATCH ทุกครั้ง (หรือ INCONCLUSIVE ชั่วคราวที่หายเอง), BTC ของ book = BTC ในบัญชี
- slippage รายงานเป็นตัวเลข (ไม่มีเกณฑ์ผ่าน/ตก เพราะ Testnet ไม่ใช่ตลาดจริง)
- drill: (1) `systemctl restart` ตอนมีออเดอร์ ต้องไม่ส่งซ้ำ (2) `kill -9` แล้วให้ systemd ปลุก (3) HALT/RESUME ด้วย
  `scripts/testnet_request.py` ระหว่างถือ BTC

## 6. ติดตั้ง (Note ทำบน VM)

1. สร้างบัญชี Spot Testnet ที่ 4 ที่ testnet.binance.vision (GitHub login อีกอัน) แล้วสร้าง Ed25519 key บน VM:
   `sudo openssl genpkey -algorithm ed25519 -out /etc/tradingasakan/testnet-SYS-ed25519.pem && sudo chown trading /etc/tradingasakan/testnet-SYS-ed25519.pem && sudo chmod 600 /etc/tradingasakan/testnet-SYS-ed25519.pem && sudo openssl pkey -in /etc/tradingasakan/testnet-SYS-ed25519.pem -pubout`
   เอา public key ที่พิมพ์ออกมาไปลงทะเบียนบนหน้า Testnet แล้วจด API key ไว้ (ห้าม paste ลงแชท)
2. env file จากของ BOT1 (แก้บัญชี, ปิดบอทไว้ก่อน, ใช้ key ใหม่, ไม่ใช้ dead-man ของ BOT1):
   `sudo cp /etc/tradingasakan/worker-BOT1.env /etc/tradingasakan/worker-SYS.env && sudo sed -i -e 's/^WORKER_ACCOUNT=.*/WORKER_ACCOUNT=SYS/' -e 's/^WORKER_BOT=.*/WORKER_BOT=off/' -e 's#^BINANCE_TESTNET_PRIVATE_KEY_PATH=.*#BINANCE_TESTNET_PRIVATE_KEY_PATH=/etc/tradingasakan/testnet-SYS-ed25519.pem#' -e '/^DEADMAN_PING_URL=/d' -e '/^BINANCE_TESTNET_API_SECRET=/d' /etc/tradingasakan/worker-SYS.env`
   แล้วใส่ API key: `read -s -p "SYS API key: " K && sudo sed -i "s/^BINANCE_TESTNET_API_KEY=.*/BINANCE_TESTNET_API_KEY=$K/" /etc/tradingasakan/worker-SYS.env && unset K && echo`
3. อัปเดตโค้ดหลัง merge แล้วเริ่ม worker (ไม่ต้อง restart DEFAULT, AI, BOT1):
   `sudo -u trading git -C /opt/tradingasakan pull --ff-only && sudo systemctl enable --now tradingasakan-worker@SYS`
   ดู log: `journalctl -u tradingasakan-worker@SYS -n 30 --no-pager` ต้องเห็น reconcile MATCH
4. บนเว็บ (ตั้งค่า → บอท): สร้างบอทบัญชี `SYS` กลยุทธ์ "ทดสอบระบบ: SMA ตัดกัน 15 นาที" เงิน 200 USDT โหมด TESTNET
   ส่งอนุมัติแล้ว approve (เครื่อง PC ต้อง pull main ก่อนเว็บจึงเห็น template ใหม่)
5. เปิดบอท: `sudo sed -i 's/^WORKER_BOT=.*/WORKER_BOT=on/' /etc/tradingasakan/worker-SYS.env && sudo systemctl restart tradingasakan-worker@SYS`

ถ้า env ของ BOT1 ไม่มีบรรทัด `WORKER_BOT=` คำสั่งข้อ 5 จะไม่เพิ่มให้ ใช้
`echo WORKER_BOT=on | sudo tee -a /etc/tradingasakan/worker-SYS.env` แทน

## 7. หยุด

retire บอทบนเว็บ (หยุดตัดสินใจและส่งคำสั่ง) หรือ `sudo systemctl disable --now tradingasakan-worker@SYS`
