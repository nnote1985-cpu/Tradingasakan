import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  apiGet, apiPost, type ApiError, type BacktestRunDetail, type BacktestRunItem, type DraftRecipe, type ProfileDraft, type ProfileDrafts,
  type RunEquity, type RunOptions, type RunTrade, type RunTrades,
} from "./api";
import { ConfirmDialog } from "./bots/ConfirmDialog";
import { Legend, LineChart, type Series } from "./LineChart";
import { openHash, useHashArgs } from "./tabs";

const PAGE = 100;
const pctText = (v: number | null | undefined, digits = 1) => v === null || v === undefined ? "–" : `${(v * 100).toFixed(digits)}%`;
const num = (v: number | null | undefined, digits = 2) => v === null || v === undefined ? "–" : v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const when = (iso: string | null) => iso ? new Date(iso).toLocaleString("th-TH", { timeZone: "UTC", dateStyle: "medium", timeStyle: "short" }) + " UTC" : "–";
const day = (iso: string) => iso.slice(0, 10);
const active = (s: string) => s === "queued" || s === "running";
const STATUS: Record<string, [string, string]> = {
  queued: ["รอคิว", "status-warn"], running: ["กำลังรัน", "status-warn"], succeeded: ["เสร็จแล้ว", "status-ok"], failed: ["ล้มเหลว", "status-bad"],
};
const EXIT: Record<RunTrade["exit_reason"], string> = {
  exit_signal: "สัญญาณออก", stop: "ชน stop", stop_gap: "ราคาเปิดต่ำกว่า stop", halt: "HALT", open_at_end: "ยังถืออยู่ตอนจบ",
};
const SKIP: Record<string, string> = {
  "ATR is not available yet": "ATR ยังคำนวณไม่ได้", "stop would be at or below zero": "stop จะต่ำกว่าหรือเท่ากับศูนย์",
  "no re-entry after a forced sell in this cycle": "ไม่ซื้อกลับในรอบที่เพิ่งถูกบังคับขาย", "trend filter is off": "ตัวกรองเทรนด์ไม่ผ่าน", "cancelled by HALT": "ยกเลิกเพราะ HALT",
};
const skipText = (r: string) => SKIP[r] ?? r.replace(/^order below (\S+) USDT \(limited by (\w+)\)$/, (_m, min: string, by: string) => `คำสั่งเล็กกว่า ${min} USDT (จำกัดโดย${LIMIT[by] ?? by})`);
const LIMIT: Record<string, string> = { risk: "งบเสี่ยง", cash: "เงินสด", target_weight: "น้ำหนักเป้าหมาย", max_exposure: "Max Exposure" };

function Chip({ status }: { status: string }) {
  const [label, cls] = STATUS[status] ?? [status, "status-warn"];
  return <span className={`status-chip ${cls}`}>{label}</span>;
}

function recipeText(p: DraftRecipe): string {
  const rule = (r: DraftRecipe["entry"]) => r ? `#${r.number} ${r.timeframe} ${Object.entries(r.params).map(([k, v]) => `${k}=${v}`).join(" ")}` : "ไม่ใช้";
  const signal = p.setup_mode === "preset"
    ? `Preset ${p.preset_profile?.name} (${p.preset_profile?.combine}) · ${p.preset_profile?.strategies.map((s) => `#${s.number} ${s.timeframe}`).join(" + ")}`
    : `Entry ${rule(p.entry)} · Filter ${rule(p.trend_filter)} · Exit ${p.exit_kind === "entry_signal" ? "ตาม Entry" : rule(p.exit_rule)}`;
  const stop = p.stop_loss.kind === "fixed_percent" ? `${p.stop_loss.percent}%` : `${p.stop_loss.kind === "trailing_atr" ? "Trailing " : ""}${p.stop_loss.atr_multiple} × ATR(${p.stop_loss.atr_period})`;
  return `${signal} · Stop ${stop} · เสี่ยง ${p.risk_per_trade_percent}%/เทรด · Exposure ≤ ${p.max_exposure_percent}%`;
}

function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return <div className="rounded-xl border border-[var(--border)] p-3"><p className="text-xs text-[var(--text-secondary)]">{label}</p><p className="mt-1 text-lg font-semibold tabular-nums">{value}</p>{sub && <p className="text-xs text-[var(--text-muted)]">{sub}</p>}</div>;
}

// ---- form -------------------------------------------------------------------------------------

function RunForm({ draftId, options }: { draftId: string; options: RunOptions }) {
  const cache = useQueryClient();
  const drafts = useQuery<ProfileDrafts, ApiError>({ queryKey: ["profile-drafts"], queryFn: () => apiGet("/api/v1/bot-profile-drafts") });
  const [profileId, setProfileId] = useState(draftId);
  useEffect(() => { if (draftId) setProfileId(draftId); }, [draftId]);
  const chosen = profileId || drafts.data?.items[0]?.profile_id || "";
  const revisions = useQuery<{ items: ProfileDraft[] }, ApiError>({ queryKey: ["draft-revisions", chosen], enabled: !!chosen,
    queryFn: () => apiGet(`/api/v1/bot-profile-drafts/${chosen}/revisions`) });
  const [revision, setRevision] = useState(0);
  const [form, setForm] = useState({ start: "2022-01-01", end: options.latest_end, cash: 10_000, cost: options.cost_models[0]?.id ?? "spot-base-v1" });
  const [requestId, setRequestId] = useState(() => crypto.randomUUID());
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const rev = revisions.data?.items.find((r) => r.revision === revision) ?? revisions.data?.items[0];
  const change = (patch: Partial<typeof form>) => { setForm({ ...form, ...patch }); setRequestId(crypto.randomUUID()); setError(""); };
  const tooLate = form.end > options.latest_end;
  const valid = !!rev && form.start < form.end && !tooLate && form.cash >= 100;

  async function run() {
    if (!rev || busy) return;
    setBusy(true); setError("");
    try {
      const out = await apiPost<{ run_id: string }>("/api/v1/backtest-runs", {
        request_id: requestId, profile_id: rev.profile_id, revision: rev.revision, profile_hash: rev.hash,
        start_utc: `${form.start}T00:00:00Z`, end_utc: `${form.end}T00:00:00Z`, initial_cash: form.cash, cost_model_id: form.cost,
      });
      await cache.invalidateQueries({ queryKey: ["backtest-runs"] });
      openHash(`backtest/run/${out.run_id}`);
    } catch (e) {
      setError((e as ApiError).message || "ส่งงาน Backtest ไม่สำเร็จ");
    } finally { setBusy(false); setConfirm(false); }
  }

  if (drafts.data && drafts.data.items.length === 0) return <div className="panel text-sm">ยังไม่มีร่าง Bot profile · สร้างที่ <a className="underline" href="#settings">Bot profiles</a> ก่อน</div>;
  return <form className="panel space-y-4" aria-label="ตั้งค่า Backtest" onSubmit={(e) => { e.preventDefault(); if (valid) setConfirm(true); }}>
    <h3 className="font-semibold">รัน Backtest จากร่าง</h3>
    <fieldset disabled={busy} className="grid gap-4 sm:grid-cols-2">
      <label className="profile-field"><span>ร่าง</span><select value={chosen} onChange={(e) => { setProfileId(e.target.value); setRevision(0); setRequestId(crypto.randomUUID()); }}>
        {drafts.data?.items.map((d) => <option key={d.profile_id} value={d.profile_id}>{d.profile.name}</option>)}</select></label>
      <label className="profile-field"><span>เวอร์ชัน (revision)</span><select value={rev?.revision ?? ""} onChange={(e) => { setRevision(Number(e.target.value)); setRequestId(crypto.randomUUID()); }}>
        {revisions.data?.items.map((r, i) => <option key={r.revision} value={r.revision}>เวอร์ชัน {r.revision}{i === 0 ? " (ล่าสุด)" : ""} · {day(r.saved_at)}</option>)}</select></label>
      <label className="profile-field"><span>วันเริ่ม (UTC)</span><input type="date" required min={options.data_from} max={options.latest_end} value={form.start} onChange={(e) => change({ start: e.target.value })} /></label>
      <label className="profile-field"><span>วันสิ้นสุด (UTC)</span><input type="date" required max={options.latest_end} value={form.end} onChange={(e) => change({ end: e.target.value })} /><small>ไม่เกิน {options.latest_end} · ปี 2026 เป็นช่วงยืนยันผล C2 ที่กันไว้</small></label>
      <label className="profile-field"><span>ทุนจำลอง (USDT)</span><input type="number" required min={100} max={10_000_000} value={form.cash} onChange={(e) => change({ cash: Number(e.target.value) })} /></label>
      <label className="profile-field"><span>ต้นทุน</span><select value={form.cost} onChange={(e) => change({ cost: e.target.value })}>
        {options.cost_models.map((c) => <option key={c.id} value={c.id}>{c.id} · fee {pctText(c.fee_rate, 2)} · slip {pctText(c.slippage, 2)}</option>)}</select></label>
    </fieldset>
    {revisions.isError && <p role="alert" className="notice">โหลดเวอร์ชันของร่างไม่ได้: {revisions.error.message}</p>}
    {rev && <div className="notice text-sm"><p className="font-semibold">ค่าที่จะตรึงไว้ในงานนี้</p><p className="mt-1">{rev.profile.name} · เวอร์ชัน {rev.revision} · hash {rev.hash.slice(0, 12)}…</p><p>{recipeText(rev.profile)}</p>
      <p className="mt-1">HALT เมื่อ drawdown ถึง {pctText(options.risk_policies[0]?.halt_drawdown, 0)} แล้วหยุดจนจบ · BTCUSDT Spot 1h · ไม่ส่งคำสั่งไป Exchange</p></div>}
    {tooLate && <p role="alert" className="notice">วันสิ้นสุดเกิน {options.latest_end} ไม่ได้</p>}
    {error && <p role="alert" className="notice">{error}</p>}
    {options.can_run ? <button className="action primary-action" type="submit" disabled={!valid || busy}>{busy ? "กำลังส่งงาน…" : "ตรวจค่าแล้วรัน Backtest"}</button>
      : <p className="text-sm text-[var(--text-secondary)]">ดูผลได้ · การรัน Backtest ต้องใช้สิทธิ์ Operator หรือ Admin</p>}
    {confirm && rev && <ConfirmDialog title="รัน Backtest?" confirmLabel="รัน Backtest" busy={busy} onCancel={() => setConfirm(false)} onConfirm={() => void run()}>
      <p>{rev.profile.name} · เวอร์ชัน {rev.revision}</p><p>{form.start} → {form.end} · ทุน {num(form.cash, 0)} USDT · {form.cost}</p>
      <p className="text-[var(--text-secondary)]">งานจะเข้าคิวและรันในเครื่องที่เปิด npm run dev อยู่ · แก้ร่างภายหลังไม่เปลี่ยนผลงานนี้</p></ConfirmDialog>}
  </form>;
}

// ---- history ----------------------------------------------------------------------------------

function History({ items }: { items: BacktestRunItem[] }) {
  if (!items.length) return <div className="panel text-sm text-[var(--text-secondary)]">ยังไม่มีประวัติ Backtest</div>;
  return <section className="panel space-y-3" aria-label="ประวัติ Backtest"><h3 className="font-semibold">ประวัติ Backtest</h3><div className="overflow-x-auto"><table className="performance-table">
    <thead><tr><th>เวลาสั่ง</th><th>ร่าง</th><th>ช่วงทดสอบ</th><th>สถานะ</th><th className="numeric">ผลตอบแทน</th><th className="numeric">B&amp;H</th><th className="numeric">Max DD</th><th className="numeric">เทรด</th><th><span className="sr-only">เปิด</span></th></tr></thead>
    <tbody>{items.map((r) => <tr key={r.run_id} data-testid="run-row"><td>{when(r.created_at)}</td><td>{r.name} · v{r.revision}</td><td>{day(r.start_utc)} → {day(r.end_utc)}</td><td><Chip status={r.status} /></td>
      <td className="numeric">{pctText(r.summary?.net_return)}</td><td className="numeric">{pctText(r.summary?.buy_and_hold.net_return)}</td><td className="numeric">{pctText(r.summary?.max_drawdown)}</td><td className="numeric">{r.summary ? r.summary.trades_closed + r.summary.trades_open : "–"}</td>
      <td><a className="filter-button whitespace-nowrap" href={`#backtest/run/${r.run_id}`}>ดูผล →</a></td></tr>)}</tbody></table></div></section>;
}

// ---- detail -----------------------------------------------------------------------------------

function Trades({ runId, total }: { runId: string; total: number }) {
  const [offset, setOffset] = useState(0);
  const q = useQuery<RunTrades, ApiError>({ queryKey: ["backtest-run-trades", runId, offset], queryFn: () => apiGet(`/api/v1/backtest-runs/${runId}/trades?offset=${offset}&limit=${PAGE}`), staleTime: Infinity });
  if (q.isPending) return <p role="status">กำลังโหลดรายการซื้อขาย…</p>;
  if (q.isError) return <p role="alert" className="notice">โหลดรายการซื้อขายไม่ได้: {q.error.message}</p>;
  return <section className="panel space-y-3" aria-label="รายการซื้อขาย"><h3 className="font-semibold">รายการซื้อขาย ({total})</h3>
    {total === 0 ? <p className="text-sm text-[var(--text-secondary)]">ไม่มีการซื้อขายในช่วงนี้</p> : <div className="overflow-x-auto"><table className="performance-table">
      <thead><tr><th>#</th><th>ตัดสินใจซื้อ</th><th className="numeric">ราคาซื้อ</th><th className="numeric">BTC</th><th>ขนาดถูกจำกัดโดย</th><th className="numeric">Stop เริ่ม → ล่าสุด</th><th>ขาย</th><th className="numeric">ราคาขาย</th><th>เหตุผล</th><th className="numeric">ค่าธรรมเนียม</th><th className="numeric">กำไร/ขาดทุน</th></tr></thead>
      <tbody>{q.data.items.map((t) => <tr key={t.n} data-testid="trade-row"><td>{t.n}</td><td>{when(t.entry_decided_at)}{t.entry_at !== t.entry_decided_at && <><br /><span className="text-xs">เติม {when(t.entry_at)}</span></>}</td>
        <td className="numeric">{num(t.entry_price)}</td><td className="numeric">{t.qty.toFixed(5)}</td><td>{LIMIT[t.size_limit] ?? t.size_limit} · เสี่ยง {num(t.risk_usdt)}</td><td className="numeric">{num(t.stop_initial)} → {num(t.stop_last)}</td>
        <td>{t.exit_at ? when(t.exit_at) : "–"}</td><td className="numeric">{num(t.exit_price)}</td><td>{EXIT[t.exit_reason]}</td><td className="numeric">{num(t.fees)}</td>
        <td className={`numeric font-semibold ${t.pnl >= 0 ? "text-[var(--gain)]" : "text-[var(--loss)]"}`}>{num(t.pnl)} ({pctText(t.ret, 2)})</td></tr>)}</tbody></table></div>}
    {total > PAGE && <div className="flex gap-2"><button className="action" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>ก่อนหน้า</button><button className="action" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>ถัดไป</button></div>}
    {q.data.skipped.length > 0 && <details><summary className="cursor-pointer text-sm">สัญญาณที่ไม่ได้ซื้อ ({q.data.skipped.length})</summary><ul className="mt-2 space-y-1 text-sm">{q.data.skipped.map((s) => <li key={s.decided_at + s.reason}>{when(s.decided_at)} · {skipText(s.reason)}</li>)}</ul></details>}
  </section>;
}

function Detail({ runId }: { runId: string }) {
  const q = useQuery<BacktestRunDetail, ApiError>({ queryKey: ["backtest-run", runId], queryFn: () => apiGet(`/api/v1/backtest-runs/${runId}`),
    refetchInterval: (query) => query.state.data && active(query.state.data.status) ? 3000 : false });
  const done = q.data?.status === "succeeded";
  const eq = useQuery<RunEquity, ApiError>({ queryKey: ["backtest-run-equity", runId], enabled: done, staleTime: Infinity, queryFn: () => apiGet(`/api/v1/backtest-runs/${runId}/equity`) });
  const series = useMemo<Series[]>(() => {
    const pts = eq.data?.points ?? [];
    return [{ key: "s", name: "กลยุทธ์", color: "var(--series-strategy)", points: pts.map((p) => ({ t: p.day, v: p.strategy, label: num(p.strategy) })) },
      { key: "b", name: "Buy & Hold", color: "var(--series-benchmark)", dash: "6 3", points: pts.map((p) => ({ t: p.day, v: p.buy_and_hold, label: num(p.buy_and_hold) })) }];
  }, [eq.data]);
  const dd = useMemo<Series[]>(() => {
    const pts = eq.data?.points ?? [];
    return [{ key: "s", name: "กลยุทธ์", color: "var(--series-strategy)", points: pts.map((p) => ({ t: p.day, v: -p.strategy_drawdown * 100, label: pctText(-p.strategy_drawdown) })) },
      { key: "b", name: "Buy & Hold", color: "var(--series-benchmark)", dash: "6 3", points: pts.map((p) => ({ t: p.day, v: -p.buy_and_hold_drawdown * 100, label: pctText(-p.buy_and_hold_drawdown) })) }];
  }, [eq.data]);
  if (q.isPending) return <p role="status">กำลังโหลดผล Backtest…</p>;
  if (q.isError) return <p role="alert" className="notice">โหลดผลไม่ได้: {q.error.message} <button onClick={() => void q.refetch()}>ลองใหม่</button></p>;
  const r = q.data, s = r.summary;
  return <div className="space-y-4">
    <section className="panel space-y-2"><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-lg font-semibold">{r.name} · เวอร์ชัน {r.revision}</h3><Chip status={r.status} /></div>
      <p className="text-sm">{day(r.start_utc)} → {day(r.end_utc)} · ทุน {num(r.initial_cash, 0)} USDT · {r.cost_model_id} · {r.spec.risk_policy_id}</p>
      <p className="text-sm text-[var(--text-secondary)]">{recipeText(r.spec.recipe)}</p>
      {active(r.status) && <p role="status" className="notice">{r.status === "queued" ? "รอ worker รับงาน · ต้องเปิด npm run dev ไว้ (worker เริ่มพร้อม API)" : "กำลังรัน · ครั้งแรกอาจใช้เวลาหลายนาทีเพื่อโหลดข้อมูลย้อนหลัง"}</p>}
      {r.status === "failed" && <p role="alert" className="notice">รันไม่สำเร็จ: {r.error}</p>}
    </section>
    {done && s && <>
      <section className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6" aria-label="สรุปผล">
        <Stat label="ผลตอบแทนสุทธิ" value={pctText(s.net_return)} sub={`B&H ${pctText(s.buy_and_hold.net_return)}`} />
        <Stat label="Max Drawdown" value={pctText(s.max_drawdown)} sub={`รายชั่วโมง ${pctText(s.max_drawdown_hourly)} · B&H ${pctText(s.buy_and_hold.max_drawdown)}`} />
        <Stat label="Sharpe" value={num(s.sharpe)} sub={`Sortino ${num(s.sortino)} · B&H ${num(s.buy_and_hold.sharpe)}`} />
        <Stat label="CAGR" value={pctText(s.cagr)} sub={`มูลค่าสุดท้าย ${num(s.final_equity)}`} />
        <Stat label="เทรดที่ปิดแล้ว" value={s.trades_closed} sub={`ชนะ ${pctText(s.win_rate, 0)} · PF ${num(s.profit_factor)} · ค้าง ${s.trades_open}`} />
        <Stat label="ต้นทุนและความเสี่ยง" value={`${num(s.fees)} USDT`} sub={`ถือ BTC ${pctText(s.exposure, 0)} ของเวลา · stop ${s.stops} · HALT ${s.halts}`} />
      </section>
      {r.events?.map((e) => <p key={e.at} role="alert" className="notice">HALT เมื่อ {when(e.at)} · drawdown {pctText(e.drawdown)}{e.sold_at && <> · ขายที่ {when(e.sold_at)} ราคา {num(e.sell_price)} · drawdown หลังขาย {pctText(e.drawdown_at_sell)}</>} · หยุดจนจบการทดสอบ</p>)}
      <section className="panel space-y-3" aria-label="มูลค่าพอร์ต">{eq.isError ? <p role="alert" className="notice">โหลดกราฟไม่ได้: {eq.error.message}</p> : <>
        <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">มูลค่าพอร์ต (USDT, ปิดวัน UTC)</h3><Legend series={series} /></div>
        <LineChart title="มูลค่าพอร์ต" series={series} yTick={(v) => num(v, 0)} />
        <h3 className="font-semibold">Drawdown</h3><LineChart title="Drawdown" series={dd} height={140} zeroLine yTick={(v) => `${v.toFixed(0)}%`} /></>}</section>
      <Trades runId={runId} total={r.trade_count ?? 0} />
    </>}
    <details className="panel text-sm"><summary className="cursor-pointer font-medium">ค่าที่ตรึงไว้และข้อมูลที่ใช้ (ใช้ทำซ้ำผล)</summary><dl className="mt-3 grid gap-x-4 gap-y-1 break-all sm:grid-cols-[12rem_1fr]">
      <dt>run_id</dt><dd>{r.run_id}</dd><dt>ร่าง · hash</dt><dd>{r.profile_id} · v{r.revision} · {r.spec.profile_hash}</dd><dt>spec hash</dt><dd>{r.spec_hash}</dd>
      <dt>engine · git commit</dt><dd>{r.engine_version} · {r.git_commit ?? "–"}</dd><dt>ชุดข้อมูล</dt><dd>{r.spec.dataset_id} · โหลดตั้งแต่ {day(r.spec.load_start_utc)} (warm-up) · {r.dataset_hash ?? "–"}</dd>
      {r.data && <><dt>ไฟล์รายเดือน</dt><dd>{r.data.files.length} ไฟล์ ({r.data.files[0]?.month} → {r.data.files[r.data.files.length - 1]?.month}) ตรวจ sha256 แล้ว</dd>
        <dt>ข้อมูลขาด</dt><dd>{r.data.gaps.length ? r.data.gaps.map((g) => `${g.from.slice(0, 16)} (${g.hours} ชม.)`).join(" · ") : "ไม่มี"}</dd></>}
      <dt>result checksum</dt><dd>{r.result_checksum ?? "–"}</dd><dt>เวลา</dt><dd>สั่ง {when(r.created_at)} · เริ่ม {when(r.started_at)} · จบ {when(r.finished_at)} · ครั้งที่ {r.attempts}</dd>
    </dl>{r.limits && <><p className="mt-3 font-medium">ข้อจำกัด</p><ul className="list-disc pl-5">{r.limits.map((l) => <li key={l}>{l}</li>)}</ul></>}</details>
  </div>;
}

export function BacktestRuns() {
  const args = useHashArgs();
  const [kind, id] = args.split("/");
  const options = useQuery<RunOptions, ApiError>({ queryKey: ["backtest-run-options"], queryFn: () => apiGet("/api/v1/backtest-runs/options"), staleTime: 300_000 });
  const runs = useQuery<{ items: BacktestRunItem[]; can_run: boolean }, ApiError>({ queryKey: ["backtest-runs"], queryFn: () => apiGet("/api/v1/backtest-runs"),
    refetchInterval: (query) => query.state.data?.items.some((r) => active(r.status)) ? 3000 : false });
  if (kind === "run" && id) return <section className="space-y-4" aria-label="ผล Backtest"><a className="text-sm underline" href="#backtest">← ประวัติ Backtest ทั้งหมด</a><Detail runId={id} /></section>;
  return <section className="space-y-5" aria-label="Backtest">
    <div><h2 className="text-lg font-semibold">Backtest จาก Bot profile</h2><p className="text-sm text-[var(--text-secondary)]">เลือกร่างและเวอร์ชัน ตรวจค่า แล้วรันกับข้อมูล BTCUSDT Spot ย้อนหลัง · ผลเก็บไว้เปิดดูได้ภายหลัง</p></div>
    {options.isError && <p role="alert" className="notice">โหลดค่าตั้ง Backtest ไม่ได้: {options.error.message}</p>}
    {options.data && <RunForm draftId={kind === "draft" ? id ?? "" : ""} options={options.data} />}
    {runs.isPending && <p role="status">กำลังโหลดประวัติ…</p>}
    {runs.isError && <p role="alert" className="notice">โหลดประวัติไม่ได้: {runs.error.message} <button onClick={() => void runs.refetch()}>ลองใหม่</button></p>}
    {runs.data && <History items={runs.data.items} />}
  </section>;
}
