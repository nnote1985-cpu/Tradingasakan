// §22.3: the mode must be unmistakable on every screen.
// "bar": full-width sticky banner (sign-in page). "chip": the same mode as the first, coloured item of the top status bar (UX P3: one top bar).
export function ShadowBanner({ mode, liveEnabled, variant = "bar" }: { mode: string; liveEnabled: boolean; variant?: "bar" | "chip" }) {
  const live = mode === "LIVE";
  const full = live ? "โหมด API: LIVE · เงินจริง" : mode === "TESTNET" ? "โหมด API: TESTNET · ส่งคำสั่งไป Binance Testnet ด้วยเงินทดสอบ" : `โหมด API: ${mode} · เงินสมมติ จำลองภายในระบบ`;
  const liveNote = liveEnabled ? "(Live เปิดอยู่ในระบบ)" : "Live ปิดอยู่";
  if (variant === "chip") {
    const short = live ? "LIVE · เงินจริง" : mode === "TESTNET" ? "TESTNET · เงินทดสอบ" : `${mode} · เงินสมมติ`;
    return (
      <span data-testid="shadow-banner" className={`mode-chip ${live ? "mode-live" : mode === "TESTNET" ? "mode-testnet" : "mode-shadow"}`}
        title={`${full} · ${live ? "" : `${liveNote} · `}โหมดของบอตแสดงแยกตามบัญชี`}>
        {short}
        <span className="sr-only">{` · ${full}`}</span>
        {!live && <span className="mode-note">{liveEnabled ? " · Live เปิด" : " · Live ปิด"}</span>}
      </span>
    );
  }
  return (
    <div data-testid="shadow-banner" role="status"
      className={`sticky top-0 z-20 px-4 py-2 text-center text-sm font-semibold ${live ? "bg-red-600 text-white" : "bg-[var(--shadow-bg)] text-[var(--shadow-fg)]"}`}>
      {full}
      {!live && <span className="ml-2 font-normal opacity-80">{liveNote}</span>}
      {!live && <span className="ml-2 font-normal opacity-80">· โหมดของบอตแสดงแยกตามบัญชี</span>}
    </div>
  );
}
