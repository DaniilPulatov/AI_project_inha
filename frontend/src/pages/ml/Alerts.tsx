import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, put } from "../../api";
import { Empty, Q, toast } from "../../components/ui";

const LABELS: Record<string, string> = {
  wape_ratio: "WAPE / validation WAPE above",
  rel_mase: "Relative MASE above",
  bias: "|Bias| above",
  psi: "Feature PSI above",
  nan_share_jump: "NaN share jump above",
  consecutive_weeks: "for at least (weeks)",
};

export default function Alerts() {
  const qc = useQueryClient();
  const [all, setAll] = useState(false);
  const q = useQuery({ queryKey: ["alerts", all], queryFn: () => api<any[]>(`/mlops/alerts?include_acknowledged=${all}`), refetchInterval: 15_000 });
  const cfg = useQuery({ queryKey: ["config"], queryFn: () => api(`/mlops/config`) });
  const [form, setForm] = useState<Record<string, number>>({});
  useEffect(() => { if (cfg.data) setForm((cfg.data as any).thresholds); }, [cfg.data]);

  const ack = useMutation({ mutationFn: (id: number) => post(`/mlops/alerts/${id}/ack`), onSuccess: () => qc.invalidateQueries({ queryKey: ["alerts"] }) });
  const evaluate = useMutation({ mutationFn: () => post(`/mlops/alerts/evaluate`), onSuccess: (r: any) => { toast(`${r.alerts_raised.length} new alert(s)`); qc.invalidateQueries({ queryKey: ["alerts"] }); } });
  const save = useMutation({ mutationFn: () => put(`/mlops/config`, form), onSuccess: () => { toast("Thresholds saved"); qc.invalidateQueries({ queryKey: ["config"] }); }, onError: (e: any) => toast(e.message, "error") });

  return (
    <>
      <div className="flex items-center gap-3"><h1 className="text-xl font-semibold">Alerts</h1>
        <label className="text-sm"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> show acknowledged</label>
        <button className="btn-ghost ml-auto" onClick={() => evaluate.mutate()}>Evaluate rules now</button></div>
      <Q q={q}>
        {(alerts) => !alerts.length ? <Empty>No alerts. 🎉</Empty> : (
          <div className="card overflow-auto text-sm">
            <table className="w-full"><thead><tr><th>Time</th><th>Severity</th><th>Kind</th><th>Details</th><th /></tr></thead>
              <tbody>{alerts.map((a) => (
                <tr key={a.id} className={`border-t border-slate-100 dark:border-slate-700 ${a.acknowledged ? "opacity-50" : ""}`}>
                  <td>{String(a.created_at).slice(0, 19)}</td>
                  <td><span className={`rounded px-1 ${a.severity === "critical" ? "bg-red-100 text-red-800" : "bg-orange-100 text-orange-800"}`}>{a.severity}</span></td>
                  <td>{a.kind}</td><td className="text-xs"><code>{JSON.stringify(a.payload)}</code></td>
                  <td>{!a.acknowledged && <button className="btn-ghost text-xs" onClick={() => ack.mutate(a.id)}>Acknowledge</button>}</td>
                </tr>
              ))}</tbody></table>
          </div>
        )}
      </Q>
      <div className="card text-sm">
        <h3 className="mb-2 font-semibold">Thresholds</h3>
        <div className="grid gap-2 md:grid-cols-3">
          {Object.keys(LABELS).map((k) => (
            <label key={k} className="flex items-center justify-between gap-2">{LABELS[k]}
              <input type="number" step="any" className="input w-24" value={form[k] ?? ""} onChange={(e) => setForm({ ...form, [k]: Number(e.target.value) })} /></label>
          ))}
        </div>
        <div className="mt-2 flex gap-2">
          <button className="btn" onClick={() => save.mutate()}>Save</button>
          <button className="btn-ghost" onClick={() => setForm((cfg.data as any).defaults)}>Reset to defaults</button>
        </div>
      </div>
    </>
  );
}
