# แจ้งเตือนราคาเข้า Telegram (price alerts)

ตั้งราคาเป้าหมายจากหน้าเว็บ (เมนู เทรดและตลาด → แจ้งเตือนราคา, `#alerts`) แล้ว VM เฝ้าราคาและส่ง Telegram ให้
แม้ปิดหน้าเว็บ เป็นการแจ้งเตือนอย่างเดียว ไม่ส่งหรือแก้คำสั่งซื้อขายใดๆ

## ทำงานอย่างไร

| ส่วน | ที่อยู่ | หน้าที่ |
| --- | --- | --- |
| ตาราง | `trading.price_alerts`, `trading.price_alert_watcher` (migration `20270102105002_price_alerts`) | เก็บแจ้งเตือนและ heartbeat ของตัวเฝ้าราคา RLS เปิด, service_role เท่านั้น |
| API | `apps/api/api/price_alerts.py` | `GET /api/v1/price-alerts` (viewer), `POST /api/v1/price-alerts`, `POST /api/v1/price-alerts/{id}/cancel` (operator) |
| ตัวเฝ้าราคา | `backend/src/trading/price_alerts/watcher.py`, systemd `tradingasakan-alerts` | อ่านราคา Binance Spot แล้วส่ง Telegram |
| หน้าเว็บ | `apps/web/src/alerts/PriceAlerts.tsx` | ฟอร์มตั้ง, รายการที่รออยู่, ประวัติ, สถานะตัวเฝ้าราคา |

- เงื่อนไข: `above` แจ้งเมื่อราคา ≥ เป้า, `below` แจ้งเมื่อราคา ≤ เป้า คู่ที่รองรับ: BTCUSDT, ETHUSDT (ราคา Spot จาก
  `data-api.binance.vision/api/v3/ticker/price`, ไม่ใช้ key)
- แต่ละรายการแจ้งครั้งเดียว: ตัวเฝ้าราคาเปลี่ยนสถานะเป็น `triggered` ด้วย update แบบมีเงื่อนไข (`status = 'active'`)
  ก่อนส่ง Telegram จึงไม่ส่งซ้ำ และรายการที่ลบจากเว็บก่อนหน้านั้นจะไม่ถูกส่ง ส่งไม่สำเร็จจะเก็บ `notify_error`
  และลองใหม่ทุก 30 วินาทีจนสำเร็จ (`notified_at`)
- Trigger กันแก้ย้อนหลัง: ตัวแจ้งเตือนแก้ไม่ได้, ลบแถวไม่ได้, สถานะเดินหน้าได้ครั้งเดียว
- รออยู่พร้อมกันได้ไม่เกิน 50 รายการ
- เช็กราคาทุก ~3 วินาที เฉพาะคู่ที่มีแจ้งเตือนรออยู่ ราคาที่แตะแล้วเด้งกลับเร็วกว่านั้นอาจไม่ถูกจับ
- ถ้าอ่านราคาไม่ได้ติดกัน 5 นาทีขณะมีแจ้งเตือนรออยู่ ส่ง Telegram เตือนหนึ่งครั้ง และแจ้งอีกครั้งเมื่อกลับมาอ่านได้

## Egress ของ Supabase

อ่านรายการแจ้งเตือนทุก 30 วินาที (ไม่กี่แถว) และเขียน heartbeat 1 แถวทุก 60 วินาที ราว 4,300 คำสั่งเล็กๆ ต่อวัน
ประมาณไม่กี่ MB ต่อวัน เทียบกับ ~80–100 MB/วันของ worker ทั้งหมด หน้าเว็บดึงรายการทุก 30 วินาทีเฉพาะตอนเปิดหน้านี้

## ติดตั้งบน VM

ใช้ `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` จาก `/etc/tradingasakan/worker.env` (ไฟล์เดียวกับสรุปรายวัน)

```
cd /opt/tradingasakan && sudo -u trading git pull
sudo cp deploy/systemd/tradingasakan-alerts.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now tradingasakan-alerts
journalctl -u tradingasakan-alerts -n 20
```

ทดสอบ: ตั้งแจ้งเตือนที่ราคาใกล้ราคาตอนนี้ (หรือเงื่อนไขที่เป็นจริงอยู่แล้ว หน้าเว็บจะบอกว่าจะแจ้งทันที)
แล้วดูว่า Telegram ได้ข้อความภายในไม่เกิน ~30 วินาที
