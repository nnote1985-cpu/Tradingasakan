import type { ReactNode } from "react";
import type { DraftRecipe, RiskPolicy } from "./api";

/** Number, date and recipe formatting shared by backtest runs and paper books. */
export const pctText = (v: number | null | undefined, digits = 1) => v === null || v === undefined ? "–" : `${(v * 100).toFixed(digits)}%`;
export const num = (v: number | null | undefined, digits = 2) => v === null || v === undefined ? "–" : v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const when = (iso: string | null) => iso ? new Date(iso).toLocaleString("th-TH", { timeZone: "UTC", dateStyle: "medium", timeStyle: "short" }) + " UTC" : "–";
export const day = (iso: string) => iso.slice(0, 10);
export const SKIP: Record<string, string> = {
  "ATR is not available yet": "ATR ยังคำนวณไม่ได้", "stop would be at or below zero": "stop จะต่ำกว่าหรือเท่ากับศูนย์",
  "no re-entry after a forced sell in this cycle": "ไม่ซื้อกลับในรอบที่เพิ่งถูกบังคับขาย", "trend filter is off": "ตัวกรองเทรนด์ไม่ผ่าน", "cancelled by HALT": "ยกเลิกเพราะ HALT",
};
export const LIMIT: Record<string, string> = { risk: "งบเสี่ยง", cash: "เงินสด", target_weight: "น้ำหนักเป้าหมาย", max_exposure: "Max Exposure" };
export const skipText = (r: string) => SKIP[r] ?? r.replace(/^order below (\S+) USDT \(limited by (\w+)\)$/, (_m, min: string, by: string) => `คำสั่งเล็กกว่า ${min} USDT (จำกัดโดย${LIMIT[by] ?? by})`);
export function recipeText(p: DraftRecipe): string {
  const rule = (r: DraftRecipe["entry"]) => r ? `#${r.number} ${r.timeframe} ${Object.entries(r.params).map(([k, v]) => `${k}=${v}`).join(" ")}` : "ไม่ใช้";
  const signal = p.setup_mode === "preset"
    ? `Preset ${p.preset_profile?.name} (${p.preset_profile?.combine}) · ${p.preset_profile?.strategies.map((s) => `#${s.number} ${s.timeframe}`).join(" + ")}`
    : `Entry ${rule(p.entry)} · Filter ${rule(p.trend_filter)} · Exit ${p.exit_kind === "entry_signal" ? "ตาม Entry" : rule(p.exit_rule)}`;
  const stop = p.stop_loss.kind === "fixed_percent" ? `${p.stop_loss.percent}%` : `${p.stop_loss.kind === "trailing_atr" ? "Trailing " : ""}${p.stop_loss.atr_multiple} × ATR(${p.stop_loss.atr_period})`;
  return `${signal} · Stop ${stop} · เสี่ยง ${p.risk_per_trade_percent}%/เทรด · Exposure ≤ ${p.max_exposure_percent}%`;
}
export function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return <div className="rounded-xl border border-[var(--border)] p-3"><p className="text-xs text-[var(--text-secondary)]">{label}</p><p className="mt-1 text-lg font-semibold tabular-nums">{value}</p>{sub && <p className="text-xs text-[var(--text-muted)]">{sub}</p>}</div>;
}

export function policyText(r: RiskPolicy): string {
  const at = `HALT เมื่อ drawdown ถึง ${pctText(r.halt_drawdown, 0)}`;
  return r.resume === "never" ? `${at} แล้วหยุดจนจบ (${r.id})`
    : `${at} แล้วพัก ${r.cooldown_days} วัน กลับมาซื้อเมื่อมีสัญญาณเข้าใหม่ (${r.id})`;
}
