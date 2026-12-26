// Display only. Amounts and ratios arrive as decimal strings computed by the API;
// nothing here feeds back into a ledger.

export function money(v: string | null, currency?: string) {
  if (v === null) return "–";
  const neg = v.startsWith("-");
  const [int, frac = ""] = (neg ? v.slice(1) : v).split(".");
  const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${neg ? "-" : ""}${grouped}.${(frac + "00").slice(0, 2)}${currency ? ` ${currency}` : ""}`;
}

/** "0.012345" -> "+1.23%"; signed unless `plain`. */
export function pct(v: string | null, plain = false) {
  if (v === null) return "–";
  const n = Number(v) * 100;
  const s = Math.abs(n).toFixed(2);
  if (plain) return `${s}%`;
  return `${n > 0 ? "+" : n < 0 ? "−" : ""}${s}%`;
}

export function dayOf(iso: string) {
  return iso.slice(0, 10);
}

// One look for every page (UX P3): grouped digits, Gregorian dates, Bangkok time unless the value is a UTC day close.
const group = (int: string) => int.replace(/\B(?=(\d{3})+(?!\d))/g, ",");

/** Any decimal string or number, grouped, trailing zeros dropped, at most `max` decimals ("10000" -> "10,000"; "0.02411000" -> "0.02411"). */
export function amount(v: string | number | null | undefined, max = 8): string {
  if (v === null || v === undefined || v === "") return "–";
  const s = typeof v === "number" ? v.toFixed(max) : v;
  if (!/^[-+]?\d+(\.\d+)?$/.test(s)) return String(v);
  const neg = s.startsWith("-");
  const [int, frac = ""] = s.replace(/^[-+]/, "").split(".");
  const f = frac.slice(0, max).replace(/0+$/, "");
  return `${neg ? "-" : ""}${group(int)}${f ? `.${f}` : ""}`;
}

/** Same as `amount` with a "+" on positive values. */
export function signedAmount(v: string | number | null | undefined, max = 8): string {
  const out = amount(v, max);
  return out !== "–" && !out.startsWith("-") && Number(String(v)) !== 0 ? `+${out}` : out;
}

const DT = new Intl.DateTimeFormat("th-TH-u-ca-gregory", { timeZone: "Asia/Bangkok", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
const DT_UTC = new Intl.DateTimeFormat("th-TH-u-ca-gregory", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });

/** "26 ธ.ค. 2026 11:03" in Bangkok time (the year is always Gregorian, never 2569). */
export function dateTime(iso: string | null | undefined): string {
  if (!iso || !Number.isFinite(Date.parse(iso))) return "–";
  return DT.format(new Date(iso));
}

/** Same layout in UTC with the suffix, for values tied to the daily UTC close. */
export function dateTimeUtc(iso: string | null | undefined): string {
  if (!iso || !Number.isFinite(Date.parse(iso))) return "–";
  return `${DT_UTC.format(new Date(iso))} UTC`;
}
