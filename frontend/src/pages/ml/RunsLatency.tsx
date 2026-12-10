import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { Chart } from "../../components/Chart";
import { Kpi, Q } from "../../components/ui";

export default function RunsLatency() {
  const q = useQuery({ queryKey: ["mlruns"], queryFn: () => api(`/mlops/runs`), refetchInterval: 10_000 });
  const [open, setOpen] = useState<string | null>(null);
  const snap = useQuery({ queryKey: ["snap", open], queryFn: () => api<any[]>(`/mlops/runs/${open}/features`), enabled: !!open });
  return (
    <>
      <h1 className="text-xl font-semibold">Runs and latency</h1>
      <Q q={q}>
        {(d: any) => (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <Kpi label="p50 latency" value={`${d.latency_ms.p50 ?? "—"} ms`} />
              <Kpi label="p90 latency" value={`${d.latency_ms.p90 ?? "—"} ms`} />
              <Kpi label="p99 latency" value={`${d.latency_ms.p99 ?? "—"} ms`} tone={d.latency_ms.p99 > 5000 ? "bad" : undefined} hint="goal: all series under 5 s" />
              <Kpi label="API error rate" value={`${(d.error_rate * 100).toFixed(1)}%`} tone={d.error_rate > 0.05 ? "bad" : "good"} hint="5xx share of recent requests" />
            </div>
            <Chart title="Forecast latency per run" unit="ms" csvRows={d.runs}
              option={{ xAxis: { type: "category", data: [...d.runs].reverse().map((r: any) => r.created_at.slice(0, 19)) }, yAxis: { type: "value" },
                series: [{ name: "latency", type: "bar", data: [...d.runs].reverse().map((r: any) => r.latency_ms) }] }} />
            <div className="card max-h-96 overflow-auto text-sm"><h3 className="mb-2 font-semibold">forecast_runs</h3>
              <table className="w-full"><thead><tr><th>Created</th><th>Target</th><th>Series</th><th>Model</th><th className="text-right">ms</th><th>Status</th><th /></tr></thead>
                <tbody>{d.runs.map((r: any) => (
                  <tr key={r.run_id}><td>{r.created_at.slice(0, 19)}</td><td>{r.target_week}</td><td>{r.n_series}</td><td>{r.model_version}</td><td className="text-right">{r.latency_ms}</td><td>{r.status}</td>
                    <td><button className="text-sky-700 underline dark:text-sky-400" onClick={() => setOpen(r.run_id)}>features</button></td></tr>
                ))}</tbody></table></div>
            {open && (
              <Q q={snap}>
                {(rows) => (
                  <div className="card max-h-96 overflow-auto text-sm"><h3 className="mb-2 font-semibold">Feature snapshot of run {open.slice(0, 8)}</h3>
                    <table className="w-full"><thead><tr><th>Feature</th><th className="text-right">mean</th><th className="text-right">std</th><th className="text-right">min</th><th className="text-right">max</th><th className="text-right">NaN</th></tr></thead>
                      <tbody>{rows.map((r) => <tr key={r.feature}><td>{r.feature}</td>{["mean", "std", "min", "max"].map((k) => <td key={k} className="text-right">{r[k]?.toFixed?.(3) ?? "—"}</td>)}<td className="text-right">{(r.nan_share * 100).toFixed(1)}%</td></tr>)}</tbody></table></div>
                )}
              </Q>
            )}
            <div className="card max-h-96 overflow-auto text-sm"><h3 className="mb-2 font-semibold">Request log</h3>
              <table className="w-full"><thead><tr><th>Time</th><th>Method</th><th>Path</th><th>Status</th><th className="text-right">ms</th></tr></thead>
                <tbody>{d.request_log.map((r: any) => <tr key={r.id} className={r.status >= 500 ? "text-red-700" : r.status >= 400 ? "text-orange-700" : ""}><td>{r.ts.slice(0, 19)}</td><td>{r.method}</td><td>{r.path}</td><td>{r.status}</td><td className="text-right">{r.latency_ms}</td></tr>)}</tbody></table></div>
          </>
        )}
      </Q>
    </>
  );
}
