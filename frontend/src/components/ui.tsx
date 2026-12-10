import type { ReactNode } from "react";
import type { UseQueryResult } from "@tanstack/react-query";

export function Skeleton({ h = 120 }: { h?: number }) {
  return <div className="animate-pulse rounded-xl bg-slate-200 dark:bg-slate-700" style={{ height: h }} />;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="card text-center text-sm text-slate-500">{children}</div>;
}

export function ErrorBox({ error }: { error: unknown }) {
  const e = error as { message?: string; code?: string };
  return (
    <div role="alert" className="card border-red-300 text-sm text-red-700 dark:text-red-300">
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
  const color = tone === "good" ? "text-emerald-700 dark:text-emerald-400" : tone === "bad" ? "text-orange-700 dark:text-orange-400" : "";
  return (
    <div className="card">
      <div className="text-xs uppercase tracking-wide text-slate-500">{label}</div>
      <div className={`mt-1 text-2xl font-semibold ${color}`}>{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: string }[]; value: T; onChange: (t: T) => void }) {
  return (
    <div role="tablist" className="flex flex-wrap gap-1 border-b border-slate-200 dark:border-slate-700">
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
