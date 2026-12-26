import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import {
  apiGet, apiPost, type ApiError, type PaperCompareDay, type PaperDaily, type PaperDetail, type PaperEvent, type PaperItem,
} from "./api";
import { ConfirmDialog } from "./bots/ConfirmDialog";
import { Legend, LineChart, type Series } from "./LineChart";
import { Stat, day, num, pctText, recipeText, skipText, when } from "./runFormat";
import { openHash } from "./tabs";

const STATUS: Record<string, [string, string]> = {
  running: ["กำลังรัน", "status-ok"], stopped: ["หยุดแล้ว", "status-warn"], diverged: ["หยุด: ผลไม่ตรง", "status-bad"],
};
const REASON: Record<string, string> = {
  "halted": "อยู่ในสถานะ HALT", "an earlier order is still waiting for a bar": "คำสั่งก่อนหน้ายังรอแท่งราคา",
  "holding; exit weight did not fall": "ถืออยู่ สัญญาณออกยังไม่ลด", "no position; entry weight did not rise": "ไม่มีสถานะ สัญญาณเข้ายังไม่เพิ่ม",
};
const FILL: Record<string, string> = { entry_signal: "สัญญาณเข้า", exit_signal: "สัญญาณออก", stop: "ชน stop", stop_gap: "ราคาเปิดต่ำกว่า stop", halt: "HALT" };
const CAUSE: Record<PaperCompareDay["cause"], [string, string]> = {
  identical: ["ตรงกัน", "status-ok"], price_data: ["ต่างเพราะข้อมูลราคา", "status-warn"], unexplained: ["อธิบายไม่ได้", "status-bad"],
};
const reasonText = (r: string) => REASON[r] ?? skipText(r);

function Chip({ map, k }: { map: Record<string, [string, string]>; k: string }) {
  const [label, cls] = map[k] ?? [k, "status-warn"];
  return <span className={`status-chip ${cls}`}>{label}</span>;
}

/** On a finished backtest run: open a paper book with the run's frozen rules. */
export function OpenPaper({ runId, name, canRun }: { runId: string; name: string; canRun: boolean }) {
  const cache = useQueryClient();
  const books = useQuery<{ items: PaperItem[] }, ApiError>({ queryKey: ["paper-runs", runId], queryFn: () => apiGet(`/api/v1/paper-runs?source_run_id=${runId}`) });
  const [cash, setCash] = useState(10_000);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [requestId, setRequestId] = useState(() => crypto.randomUUID());
  const start = new Date(Date.UTC(new Date().getUTCFullYear(), new Date().getUTCMonth(), new Date().getUTCDate() + 1)).toISOString().slice(0, 10);
  async function open() {
    setBusy(true); setError("");
    try {
      const r = await apiPost<{ paper_id: string }>("/api/v1/paper-runs", { request_id: requestId, source_run_id: runId, initial_cash: cash });
      await cache.invalidateQueries({ queryKey: ["paper-runs"] });
      setRequestId(crypto.randomUUID());
      openHash(`backtest/paper/${r.paper_id}`);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); setConfirm(false); }
  }
  return <section className="panel space-y-3" aria-label="พอร์ต Paper จาก run นี้">
    <h3 className="font-semibold">พอร์ต Paper จาก run นี้</h3>
    <p className="text-sm text-[var(--text-secondary)]">ใช้กฎที่ตรึงไว้ใน run นี้เดินหน้ากับราคาจริงทุกชั่วโมง ด้วย engine ตัวเดียวกับ Backtest · ไม่ส่งคำสั่งไป exchange · แยกจากพอร์ตจำลองเดิม</p>
    {books.data?.items.length ? <ul className="space-y-1 text-sm">{books.data.items.map((b) => <li key={b.paper_id}><a className="underline" href={`#backtest/paper/${b.paper_id}`}>{b.name}</a> · เริ่ม {day(b.start_at)} · <Chip map={STATUS} k={b.status} /></li>)}</ul> : null}
    {canRun ? <div className="flex flex-wrap items-end gap-3">
      <label className="text-sm">ทุนตั้งต้น (USDT)<input className="field mt-1 block w-36" type="number" min={100} max={10_000_000} value={cash} onChange={(e) => setCash(Number(e.target.value))} /></label>
      <button className="action" disabled={busy || !(cash >= 100 && cash <= 10_000_000)} onClick={() => setConfirm(true)}>เปิดพอร์ต Paper</button>
    </div> : <p className="text-sm text-[var(--text-secondary)]">ต้องมีสิทธิ์ operator จึงเปิดพอร์ตได้</p>}
    {error && <p role="alert" className="notice">{error}</p>}
    {confirm && <ConfirmDialog title="เปิดพอร์ต Paper?" confirmLabel="เปิดพอร์ต" busy={busy} onCancel={() => setConfirm(false)} onConfirm={() => void open()}>
      <p>{name} · ทุน {num(cash, 0)} USDT</p><p>เริ่มตัดสินใจครั้งแรก {start} 00:00 UTC (07:00 เวลาไทย)</p>
      <p className="text-[var(--text-secondary)]">ตัวรันบน VM ทำงานทุกชั่วโมง · แก้ร่างภายหลังไม่เปลี่ยนพอร์ตนี้ · หยุดได้แต่ลบไม่ได้</p></ConfirmDialog>}
  </section>;
}

export function PaperList() {
  const q = useQuery<{ items: PaperItem[] }, ApiError>({ queryKey: ["paper-runs"], queryFn: () => apiGet("/api/v1/paper-runs") });
  if (q.isPending) return <p role="status">กำลังโหลดพอร์ต Paper…</p>;
  if (q.isError) return <p role="alert" className="notice">โหลดพอร์ต Paper ไม่ได้: {q.error.message}</p>;
  if (!q.data.items.length) return <div className="panel text-sm text-[var(--text-secondary)]">ยังไม่มีพอร์ต Paper · เปิดได้จากหน้าผล Backtest ที่รันเสร็จแล้ว</div>;
  return <section className="panel space-y-3" aria-label="พอร์ต Paper"><h3 className="font-semibold">พอร์ต Paper ตามเวอร์ชัน</h3><div className="overflow-x-auto"><table className="performance-table">
    <thead><tr><th>ชื่อ</th><th>เริ่ม</th><th>สถานะ</th><th className="numeric">มูลค่า</th><th className="numeric">ผลตอบแทน</th><th className="numeric">B&amp;H</th><th>คำนวณถึง</th><th><span className="sr-only">เปิด</span></th></tr></thead>
    <tbody>{q.data.items.map((b) => <tr key={b.paper_id} data-testid="paper-row"><td>{b.name} · v{b.revision}</td><td>{day(b.start_at)}</td><td><Chip map={STATUS} k={b.status} /></td>
      <td className="numeric">{num(b.state?.equity)}</td><td className="numeric">{pctText(b.summary?.net_return)}</td><td className="numeric">{pctText(b.summary?.buy_and_hold.net_return)}</td>
      <td>{b.last_end ? when(b.last_end) : "ยังไม่เริ่ม"}</td><td><a className="filter-button whitespace-nowrap" href={`#backtest/paper/${b.paper_id}`}>ดู →</a></td></tr>)}</tbody></table></div></section>;
}

function Events({ paperId }: { paperId: string }) {
  const [kind, setKind] = useState<"" | "decision" | "buy" | "sell">("");
  const q = useQuery<{ items: PaperEvent[] }, ApiError>({ queryKey: ["paper-events", paperId, kind], queryFn: () => apiGet(`/api/v1/paper-runs/${paperId}/events?limit=200${kind ? `&kind=${kind}` : ""}`) });
  return <section className="panel space-y-3" aria-label="บันทึกการตัดสินใจ">
    <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">บันทึกการตัดสินใจและคำสั่งจำลอง</h3>
      <div className="flex gap-1">{([["", "ทั้งหมด"], ["decision", "การตัดสินใจ"], ["buy", "ซื้อ"], ["sell", "ขาย"]] as const).map(([k, l]) =>
        <button key={k} className={`filter-button ${kind === k ? "is-active" : ""}`} aria-pressed={kind === k} onClick={() => setKind(k)}>{l}</button>)}</div></div>
    {q.isPending ? <p role="status">กำลังโหลด…</p> : q.isError ? <p role="alert" className="notice">โหลดไม่ได้: {q.error.message}</p> : !q.data.items.length ? <p className="text-sm text-[var(--text-secondary)]">ยังไม่มีเหตุการณ์</p> :
      <div className="overflow-x-auto"><table className="performance-table"><thead><tr><th>เวลา (UTC)</th><th>เหตุการณ์</th><th>รายละเอียด</th><th>บันทึกเมื่อ</th></tr></thead><tbody>
        {q.data.items.map((e) => <tr key={e.key} data-testid="paper-event"><td>{when(e.at)}</td>
          <td>{e.kind === "decision" ? (e.payload.action === "buy" ? "ตัดสินใจซื้อ" : e.payload.action === "sell" ? "ตัดสินใจขาย" : e.payload.action === "skip" ? "ข้ามสัญญาณ" : "ไม่ซื้อขาย")
            : e.kind === "buy" ? "ซื้อ (จำลอง)" : e.kind === "sell" ? "ขาย (จำลอง)" : e.kind === "skip" ? "ข้ามคำสั่ง" : "HALT"}</td>
          <td>{e.kind === "decision" ? <>{e.payload.reason ? reasonText(e.payload.reason) : "ตามสัญญาณ"} · entry {e.payload.entry_w} · exit {e.payload.exit_w}{e.payload.filter_ok ? "" : " · ตัวกรองไม่ผ่าน"}</>
            : e.kind === "buy" || e.kind === "sell" ? <>{e.payload.qty.toFixed(5)} BTC @ {num(e.payload.price)} · ค่าธรรมเนียม {num(e.payload.fee)} · {FILL[e.payload.reason] ?? e.payload.reason} · เงินสดหลัง {num(e.payload.cash_after)}{e.payload.stop ? ` · stop ${num(e.payload.stop)}` : ""}</>
            : e.kind === "skip" ? skipText(e.payload.reason) : e.kind === "halt" ? ("drawdown" in e.payload ? <>drawdown {pctText(e.payload.drawdown)}</> : <>กลับมาเทรดได้ (HALT {when(e.payload.halted_at)})</>) : null}</td>
          <td className="text-xs">{when(e.recorded_at)}</td></tr>)}</tbody></table></div>}
  </section>;
}

function Compare({ paperId }: { paperId: string }) {
  const q = useQuery<{ days: PaperCompareDay[] }, ApiError>({ queryKey: ["paper-compare", paperId], queryFn: () => apiGet(`/api/v1/paper-runs/${paperId}/compare`) });
  return <section className="panel space-y-3" aria-label="เทียบ Paper กับการเล่นข้อมูลซ้ำ">
    <h3 className="font-semibold">เทียบ Paper กับการเล่นข้อมูลซ้ำ (Binance archive)</h3>
    <p className="text-sm text-[var(--text-secondary)]">ทุกวันที่จบแล้ว ระบบรันกฎเดิมซ้ำบนไฟล์ archive ที่ตรวจ sha256 แล้ว (Binance ออกไฟล์วันถัดไป) และแยกความต่างจากราคา เวลาที่เห็นข้อมูล และต้นทุน</p>
    {q.isPending ? <p role="status">กำลังโหลด…</p> : q.isError ? <p role="alert" className="notice">โหลดไม่ได้: {q.error.message}</p> : !q.data.days.length ? <p className="text-sm text-[var(--text-secondary)]">ยังไม่มีวันที่เทียบได้</p> :
      <div className="overflow-x-auto"><table className="performance-table"><thead><tr><th>วัน</th><th>ผล</th><th className="numeric">แท่งต่าง (วันนี้/สะสม)</th><th className="numeric">เห็นข้อมูลช้าสุด</th><th className="numeric">มูลค่า Paper</th><th className="numeric">มูลค่า Replay</th><th className="numeric">ส่วนต่าง</th><th className="numeric">ค่าธรรมเนียมสะสม P/R</th><th>เหตุการณ์ที่ต่าง</th></tr></thead><tbody>
        {q.data.days.map((d) => <tr key={d.day} data-testid="compare-row"><td>{d.day}</td><td><Chip map={CAUSE} k={d.cause} /></td><td className="numeric">{d.bars.differ}/{d.bars_differ_to_date}</td>
          <td className="numeric">{d.seen_lag_seconds.max === null ? "–" : `${Math.round(d.seen_lag_seconds.max)} วิ`}{d.seen_lag_seconds.late ? ` (ช้า ${d.seen_lag_seconds.late} แท่ง)` : ""}</td>
          <td className="numeric">{num(d.equity.paper)}</td><td className="numeric">{num(d.equity.replay)}</td><td className="numeric">{num(d.equity.gap)}</td>
          <td className="numeric">{num(d.fees_to_date.paper)} / {num(d.fees_to_date.replay)}</td><td className="text-xs">{d.events.differ.length ? d.events.differ.join(", ") : "–"}</td></tr>)}</tbody></table></div>}
  </section>;
}

export function PaperView({ paperId }: { paperId: string }) {
  const cache = useQueryClient();
  const q = useQuery<PaperDetail, ApiError>({ queryKey: ["paper-run", paperId], queryFn: () => apiGet(`/api/v1/paper-runs/${paperId}`), refetchInterval: 300_000 });
  const daily = useQuery<PaperDaily, ApiError>({ queryKey: ["paper-daily", paperId], queryFn: () => apiGet(`/api/v1/paper-runs/${paperId}/daily`) });
  const [stopping, setStopping] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const series = useMemo<Series[]>(() => {
    const pts = daily.data?.points ?? [];
    return [{ key: "s", name: "Paper", color: "var(--series-strategy)", points: pts.map((p) => ({ t: p.day, v: p.equity, label: num(p.equity) })) },
      { key: "b", name: "Buy & Hold", color: "var(--series-benchmark)", dash: "6 3", points: pts.map((p) => ({ t: p.day, v: p.buy_and_hold, label: num(p.buy_and_hold) })) }];
  }, [daily.data]);
  async function stop() {
    setBusy(true); setError("");
    try { await apiPost(`/api/v1/paper-runs/${paperId}/stop`, { reason: "หยุดจากหน้าเว็บ" }); await cache.invalidateQueries({ queryKey: ["paper-run", paperId] }); await cache.invalidateQueries({ queryKey: ["paper-runs"] }); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); setStopping(false); }
  }
  if (q.isPending) return <p role="status">กำลังโหลดพอร์ต Paper…</p>;
  if (q.isError) return <p role="alert" className="notice">โหลดพอร์ตไม่ได้: {q.error.message} <button onClick={() => void q.refetch()}>ลองใหม่</button></p>;
  const b = q.data, st = b.state, s = b.summary;
  const notStarted = !b.last_end;
  return <div className="space-y-4">
    <section className="panel space-y-2"><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-lg font-semibold">{b.name}</h3><Chip map={STATUS} k={b.status} /></div>
      <p className="text-sm">เริ่ม {when(b.start_at)} · ทุน {num(b.initial_cash, 0)} USDT · {b.cost_model_id} · {b.spec.risk_policy_id} · จาก <a className="underline" href={`#backtest/run/${b.source_run_id}`}>Backtest run</a> (ร่าง v{b.revision})</p>
      <p className="text-sm text-[var(--text-secondary)]">{recipeText(b.spec.recipe)}</p>
      <p className="text-sm">คำนวณถึง {b.last_end ? when(b.last_end) : "–"} · ตรวจล่าสุด {when(b.last_step_at)}</p>
      {notStarted && b.status === "running" && <p role="status" className="notice">รอเริ่ม {when(b.start_at)} · ตัวรันบน VM โหลดข้อมูล warm-up ไว้แล้วถ้าทำงานอยู่ (ถ้า "ตรวจล่าสุด" ว่างนาน ให้ตรวจ service tradingasakan-paper)</p>}
      {b.last_error && <p role="alert" className="notice">รอบล่าสุดคำนวณไม่ได้: {b.last_error}</p>}
      {b.status !== "running" && <p role="alert" className="notice">{b.status === "diverged" ? "หยุดเพราะผลคำนวณซ้ำไม่ตรงกับที่บันทึกไว้" : "หยุดแล้ว"} {when(b.stopped_at)}: <span className="break-all">{b.stop_reason}</span></p>}
      {b.status === "running" && b.can_run && <button className="action" disabled={busy} onClick={() => setStopping(true)}>หยุดพอร์ตนี้</button>}
      {error && <p role="alert" className="notice">{error}</p>}
    </section>
    {st && <section className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6" aria-label="สถานะพอร์ต">
      <Stat label="มูลค่าพอร์ต" value={num(st.equity)} sub={`ผลตอบแทน ${pctText(s?.net_return)} · B&H ${pctText(s?.buy_and_hold.net_return)}`} />
      <Stat label="เงินสด" value={`${num(st.cash)} USDT`} sub={`ค่าธรรมเนียมรวม ${num(st.fees)}`} />
      <Stat label="BTC" value={st.qty.toFixed(5)} sub={`ราคาปิดล่าสุด ${num(st.close)}`} />
      <Stat label="Stop" value={st.stop ? num(st.stop) : "–"} sub={st.halted ? "HALT แล้ว" : st.pending ? `รอคำสั่ง ${st.pending}` : "ไม่มีคำสั่งค้าง"} />
      <Stat label="Max Drawdown" value={pctText(s?.max_drawdown)} sub={`จุดสูงสุด ${num(st.peak)}`} />
      <Stat label="เทรด" value={s ? s.trades_closed + s.trades_open : "–"} sub={s ? `ปิดแล้ว ${s.trades_closed} · stop ${s.stops}` : ""} />
    </section>}
    {(daily.data?.points.length ?? 0) > 1 && <section className="panel space-y-3" aria-label="มูลค่าพอร์ตรายวัน">
      <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">มูลค่าพอร์ต (USDT, ปิดวัน UTC)</h3><Legend series={series} /></div>
      <LineChart title="มูลค่าพอร์ต Paper" series={series} yTick={(v) => num(v, 0)} /></section>}
    {!notStarted && <><Events paperId={paperId} /><Compare paperId={paperId} /></>}
    <details className="panel text-sm"><summary className="cursor-pointer font-medium">ค่าที่ตรึงไว้</summary><dl className="mt-3 grid gap-x-4 gap-y-1 break-all sm:grid-cols-[12rem_1fr]">
      <dt>paper_id</dt><dd>{b.paper_id}</dd><dt>spec hash</dt><dd>{b.spec_hash}</dd><dt>ร่าง · hash</dt><dd>{b.profile_id} · v{b.revision} · {b.spec.profile_hash}</dd>
      <dt>engine</dt><dd>{b.engine_version}</dd><dt>ข้อมูล</dt><dd>{b.spec.dataset_id} · warm-up ตั้งแต่ {day(b.spec.load_start_utc)}</dd></dl></details>
    {stopping && <ConfirmDialog title="หยุดพอร์ต Paper นี้?" confirmLabel="หยุดพอร์ต" danger busy={busy} onCancel={() => setStopping(false)} onConfirm={() => void stop()}>
      <p>{b.name}</p><p className="text-[var(--text-secondary)]">หยุดแล้วเริ่มใหม่ไม่ได้ ประวัติยังเก็บไว้ทั้งหมด · ถ้าต้องการรันต่อให้เปิดพอร์ตใหม่จาก run เดิม</p></ConfirmDialog>}
  </div>;
}
