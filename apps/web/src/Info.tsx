import type { ReactNode } from "react";

// UX P3: long explanations fold behind a small ⓘ so the numbers come first. The text stays in the page (and for screen readers and search).
export function Info({ children, label = "วิธีคิด / หมายเหตุ", className = "" }: { children: ReactNode; label?: string; className?: string }) {
  return (
    <details className={`info-note ${className}`}>
      <summary><span aria-hidden="true">ⓘ</span> {label}</summary>
      <div className="info-body">{children}</div>
    </details>
  );
}
