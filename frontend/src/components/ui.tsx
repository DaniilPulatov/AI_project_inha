import type { ReactNode } from "react";
import type { UseQueryResult } from "@tanstack/react-query";

export function Skeleton({ h = 120 }: { h?: number }) {
  return <div className="breathe bg-wash" style={{ height: h }} />;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="card muted text-sm">{children}</div>;
}

export function ErrorBox({ error }: { error: unknown }) {
  const e = error as { message?: string; code?: string };
  return (
    <div role="alert" className="card border-bad text-sm text-bad">
      {e?.code && <b>{e.code}: </b>}
      {e?.message ?? String(error)}
    </div>
  );
}

/** Loading skeleton / error / content for one query. */
export function Q<T>({ q, children, h }: { q: UseQueryResult<T>; children: (d: T) => ReactNode; h?: number }) {
  if (q.isLoading) return <Skeleton h={h} />;
  if (q.isError) return <ErrorBox error={q.error} />;
  return <>{q.data !== undefined && children(q.data)}</>;
}

export function Kpi({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: "good" | "bad" }) {
  const color = tone === "good" ? "text-good" : tone === "bad" ? "text-bad" : "";
  return (
    <div className="card">
      <div className="muted text-xs font-semibold uppercase tracking-wider">{label}</div>
      <div className={`numeral mt-4 text-5xl ${color}`}>{value}</div>
      {hint && <div className="muted mt-2 text-xs">{hint}</div>}
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: string }[]; value: T; onChange: (t: T) => void }) {
  return (
    <div role="tablist" className="flex flex-wrap gap-6 border-b border-rule">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} className={`tab ${value === t.id ? "tab-active" : ""}`} onClick={() => onChange(t.id)}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

/** Simple toast area fed by a global event. */
export function toast(message: string, kind: "ok" | "error" = "ok") {
  window.dispatchEvent(new CustomEvent("toast", { detail: { message, kind } }));
}

/** Sort direction mark for table headers (the header also carries aria-sort). */
export function Caret({ asc }: { asc: boolean }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 10 6" className={`ml-1 inline size-2.5 ${asc ? "rotate-180" : ""}`}>
      <path d="M0 0h10L5 6z" fill="currentColor" />
    </svg>
  );
}
