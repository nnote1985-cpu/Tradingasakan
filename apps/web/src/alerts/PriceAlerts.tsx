import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { type ApiError, apiGet, apiPost, type PriceAlert, type PriceAlerts as Alerts } from "../api";
import { amount, dateTime } from "../format";
import { useLiveTicker } from "../liveTicker";

const SYMBOLS = ["BTCUSDT", "ETHUSDT"] as const;
const COND = { above: "ขึ้นแตะ ≥", below: "ลงแตะ ≤" } as const;
const errText = (e: unknown) => (e as Partial<ApiError>)?.message ?? String(e);
const price = (v: string | null | undefined) => amount(v, 2);

/** Alert would fire on the watcher's next look: tell the user before they add it. */
export function alreadyReached(direction: "above" | "below", target: string, live: string | null): boolean {
  const t = Number(target), p = Number(live);
  if (!live || !target || !Number.isFinite(t) || !Number.isFinite(p) || t <= 0) return false;
  return direction === "above" ? p >= t : p <= t;
}

function WatcherLine({ w }: { w: Alerts["watcher"] }) {
  if (!w) return <p className="notice" data-testid="watcher">ตัวเฝ้าราคาบน VM ยังไม่เริ่ม (tradingasakan-alerts) แจ้งเตือนที่ตั้งไว้จะยังไม่ถูกส่ง</p>;
  if (w.stale) return <p className="notice" data-testid="watcher">ตัวเฝ้าราคาเงียบไปตั้งแต่ {dateTime(w.seen_at)} แจ้งเตือนอาจไม่ถูกส่ง ตรวจ tradingasakan-alerts บน VM</p>;
  return (
    <p className="text-xs text-[var(--text-muted)]" data-testid="watcher">
      <span className="status-ok rounded px-1.5">ตัวเฝ้าราคาทำงานอยู่</span> บน VM ล่าสุด {dateTime(w.seen_at)} · ส่งเข้า Telegram แม้ปิดหน้าเว็บ · เช็กราคาทุก ~3 วินาที
      {w.last_error ? ` · ข้อผิดพลาดล่าสุด: ${w.last_error}` : ""}
    </p>
  );
}

function AlertRow({ a, canEdit, onCancel }: { a: PriceAlert; canEdit: boolean; onCancel: (id: number) => void }) {
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-[var(--border)] pb-2 text-sm">
      <span className="font-medium">{a.symbol}</span>
      <span className={a.direction === "above" ? "text-[var(--gain)]" : "text-[var(--loss)]"}>{COND[a.direction]} {price(a.target)}</span>
      {a.note && <span className="text-[var(--text-secondary)]">{a.note}</span>}
      <span className="text-xs text-[var(--text-muted)]">ตั้งเมื่อ {dateTime(a.created_at)}</span>
      {a.status === "triggered" && (
        <span className="text-xs">
          แจ้งแล้ว {dateTime(a.triggered_at)} ที่ {price(a.trigger_price)} ·{" "}
          {a.notified_at ? <span className="text-[var(--gain)]">ส่ง Telegram แล้ว</span> : <span className="text-[var(--warn-fg)]">ยังส่ง Telegram ไม่สำเร็จ{a.notify_error ? ` (${a.notify_error})` : ""} กำลังลองใหม่</span>}
        </span>
      )}
      {a.status === "cancelled" && <span className="text-xs text-[var(--text-muted)]">ลบแล้ว {dateTime(a.cancelled_at)}</span>}
      {a.status === "active" && canEdit && <button type="button" className="action ml-auto text-xs" onClick={() => onCancel(a.id)}>ลบ</button>}
    </li>
  );
}

/** Price alerts: set a target here, the VM watches it and sends Telegram once (docs/price-alerts-plan.md). */
export function PriceAlerts() {
  const qc = useQueryClient();
  const [symbol, setSymbol] = useState<(typeof SYMBOLS)[number]>("BTCUSDT");
  const [direction, setDirection] = useState<"above" | "below">("above");
  const [target, setTarget] = useState("");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [view, setView] = useState<"active" | "done">("active");
  const live = useLiveTicker(`${symbol.toLowerCase()}@miniTicker`);
  const q = useQuery<Alerts, ApiError>({ queryKey: ["price-alerts"], queryFn: () => apiGet<Alerts>("/api/v1/price-alerts"), refetchInterval: 30_000 });
  if (q.isPending) return <p>กำลังโหลด…</p>;
  if (q.isError) return <div role="alert"><p>{q.error.message ?? "โหลดแจ้งเตือนราคาไม่สำเร็จ"}</p><button className="action mt-2" onClick={() => void q.refetch()}>ลองใหม่</button></div>;
  const d = q.data;
  if (!d.available) return <div data-testid="not-open" className="panel"><p className="font-medium">ยังไม่มีตารางแจ้งเตือนราคาในฐานข้อมูล</p></div>;
  const active = d.alerts.filter((a) => a.status === "active");
  const done = d.alerts.filter((a) => a.status !== "active");
  const valid = /^\d+(\.\d{1,8})?$/.test(target) && Number(target) > 0;
  const now = live.price;
  const fireNow = valid && alreadyReached(direction, target, now);

  const add = async () => {
    setBusy(true); setMsg(null);
    try {
      const r = await apiPost<{ id: number }>("/api/v1/price-alerts", { symbol, direction, target, note: note.trim() });
      setMsg({ ok: true, text: `ตั้งแจ้งเตือน #${r.id} แล้ว ตัวเฝ้าราคาจะเริ่มดูภายใน 30 วินาที` });
      setTarget(""); setNote("");
      void qc.invalidateQueries({ queryKey: ["price-alerts"] });
    } catch (e) { setMsg({ ok: false, text: errText(e) }); }
    setBusy(false);
  };
  const cancel = async (id: number) => {
    setMsg(null);
    try {
      await apiPost(`/api/v1/price-alerts/${id}/cancel`, {});
      void qc.invalidateQueries({ queryKey: ["price-alerts"] });
    } catch (e) { setMsg({ ok: false, text: errText(e) }); }
  };
  const list = view === "active" ? active : done;
  return (
    <div className="space-y-3">
      <section className="panel space-y-3" data-testid="alert-form">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-lg font-semibold">ตั้งแจ้งเตือนราคา</h2>
          <span className="text-sm text-[var(--text-secondary)]">ราคาล่าสุด {symbol}: <span className="font-medium tabular-nums">{now ? price(now) : "–"}</span></span>
        </div>
        <WatcherLine w={d.watcher} />
        {!d.can_edit && <p className="notice">ดูได้อย่างเดียว ต้องเป็นผู้ดูแล (operator) จึงจะตั้งหรือลบแจ้งเตือนได้</p>}
        <div className="grid gap-3 sm:grid-cols-[auto_auto_1fr]">
          <div className="text-sm">คู่<div className="mt-1 flex gap-1" role="group" aria-label="คู่">
            {SYMBOLS.map((s) => <button key={s} type="button" aria-pressed={symbol === s} className={`filter-button flex-1 ${symbol === s ? "filter-active" : ""}`} onClick={() => { setSymbol(s); setMsg(null); }}>{s}</button>)}
          </div></div>
          <div className="text-sm">เงื่อนไข<div className="mt-1 flex gap-1" role="group" aria-label="เงื่อนไข">
            {(["above", "below"] as const).map((x) => <button key={x} type="button" aria-pressed={direction === x} className={`filter-button flex-1 ${direction === x ? "filter-active" : ""}`} onClick={() => setDirection(x)}>{COND[x]}</button>)}
          </div></div>
          <label className="text-sm">ราคาเป้าหมาย<input inputMode="decimal" aria-label="ราคาเป้าหมาย" className="mt-1 w-full rounded border border-[var(--border)] bg-[var(--surface-1)] p-2 tabular-nums" value={target} placeholder={now ? price(now).replace(/,/g, "") : ""} onChange={(e) => { setTarget(e.target.value.trim().replace(/,/g, "")); setMsg(null); }} /></label>
        </div>
        <div className="flex flex-wrap gap-2">
          <input aria-label="บันทึกช่วยจำ" maxLength={200} className="min-w-0 flex-1 rounded border border-[var(--border)] bg-[var(--surface-1)] p-2 text-sm" placeholder="บันทึกช่วยจำ (ไม่บังคับ) เช่น แนวรับสำคัญ, รอเข้า Buy" value={note} onChange={(e) => setNote(e.target.value)} />
          <button type="button" className="action primary-action" disabled={!valid || busy || !d.can_edit || active.length >= d.max_active} onClick={() => void add()}>+ เพิ่มแจ้งเตือน</button>
        </div>
        {target && !valid && <p className="text-sm text-[var(--loss)]">ใส่ราคาเป็นตัวเลขมากกว่า 0</p>}
        {fireNow && <p className="notice" data-testid="fire-now">ราคาตอนนี้ {price(now)} {direction === "above" ? "สูงกว่า" : "ต่ำกว่า"}เป้าอยู่แล้ว ถ้าเพิ่มจะแจ้งเข้า Telegram ทันที</p>}
        {msg && <p role={msg.ok ? undefined : "alert"} className={`text-sm ${msg.ok ? "text-[var(--gain)]" : "text-[var(--loss)]"}`}>{msg.text}</p>}
        <p className="text-xs text-[var(--text-muted)]">ใช้ราคา Binance Spot · แต่ละรายการแจ้งครั้งเดียวแล้วย้ายไปประวัติ · ราคาที่แตะแล้วเด้งกลับเร็วกว่า 3 วินาทีอาจไม่ถูกจับ · ข้อมูลเพื่อติดตาม ไม่ใช่คำแนะนำการลงทุน</p>
      </section>
      <section className="panel space-y-3">
        <div className="flex gap-1" role="group" aria-label="รายการแจ้งเตือน">
          <button type="button" aria-pressed={view === "active"} className={`filter-button ${view === "active" ? "filter-active" : ""}`} onClick={() => setView("active")}>รออยู่ ({active.length})</button>
          <button type="button" aria-pressed={view === "done"} className={`filter-button ${view === "done" ? "filter-active" : ""}`} onClick={() => setView("done")}>ประวัติ ({done.length})</button>
        </div>
        {list.length ? <ul data-testid="alert-list" className="space-y-2">{list.map((a) => <AlertRow key={a.id} a={a} canEdit={d.can_edit} onCancel={(id) => void cancel(id)} />)}</ul>
          : <p className="rounded-lg border border-dashed border-[var(--border)] p-6 text-center text-sm text-[var(--text-muted)]">{view === "active" ? "ยังไม่มีแจ้งเตือนที่รออยู่" : "ยังไม่มีประวัติ"}</p>}
      </section>
    </div>
  );
}
