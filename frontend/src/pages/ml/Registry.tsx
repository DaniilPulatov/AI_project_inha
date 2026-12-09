import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../../api";
import { Q, toast } from "../../components/ui";

const M = ["wape", "rel_mase", "mase", "mase_median", "rmsle", "bias", "naive_wape", "naive_rmsle"];

export default function Registry() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["models"], queryFn: () => api<any[]>("/mlops/models") });
  const done = (msg: string) => { toast(msg); qc.invalidateQueries({ queryKey: ["models"] }); };
  const promote = useMutation({ mutationFn: (v: string) => post(`/mlops/models/${v}/promote`), onSuccess: (r: any) => done(`${r.version} is now champion`), onError: (e: any) => toast(e.message, "error") });
  const rollback = useMutation({ mutationFn: () => post(`/mlops/models/rollback`), onSuccess: (r: any) => done(`rolled back to ${r.version}`), onError: (e: any) => toast(e.message, "error") });
  return (
    <>
      <div className="flex items-center gap-2"><h1 className="text-xl font-semibold">Model registry</h1>
        <button className="btn-ghost ml-auto" onClick={() => confirm("Return to the previous champion?") && rollback.mutate()}>Rollback champion</button></div>
      <Q q={q}>
        {(models) => (
          <div className="space-y-3">
            {models.map((m) => (
              <details key={m.version} className="card" open={m.status === "champion"}>
                <summary className="flex cursor-pointer flex-wrap items-center gap-3">
                  <b>{m.version}</b>
                  <span className={`rounded px-2 text-xs ${m.status === "champion" ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900 dark:text-emerald-200" : "bg-slate-200 dark:bg-slate-700"}`}>{m.status}</span>
                  <span className="text-sm text-slate-500">train {m.train_start} → {m.train_end}</span>
                  <span className="text-sm">WAPE {m.val_metrics.wape} · rel. MASE {m.val_metrics.rel_mase}</span>
                  {m.status !== "champion" && <button className="btn ml-auto" onClick={(e) => { e.preventDefault(); promote.mutate(m.version); }}>Promote</button>}
                </summary>
                <div className="mt-3 grid gap-4 text-sm md:grid-cols-3">
                  <div><h3 className="font-semibold">Validation metrics</h3>
                    <p className="text-xs text-slate-500">{m.val_metrics.val_start} → {m.val_metrics.val_end}, {m.val_metrics.n_series} series</p>
                    <table>{M.map((k) => <tr key={k}><td>{k}</td><td className="text-right">{m.val_metrics[k]}</td></tr>)}</table>
                    <p className="mt-1 text-xs text-slate-500">rel. MASE below 1 = better than "same as last week".</p></div>
                  <div><h3 className="font-semibold">Params</h3><pre className="text-xs">{JSON.stringify(m.params, null, 1)}</pre></div>
                  <div><h3 className="font-semibold">Features ({m.feature_list.length})</h3><div className="max-h-60 overflow-auto text-xs">{m.feature_list.join(", ")}</div>
                    <p className="mt-2 text-xs text-slate-500">artifact: {m.artifact_path}</p></div>
                </div>
              </details>
            ))}
            {!models.length && <div className="card text-sm">No models registered. Train one: <code>make train</code>.</div>}
          </div>
        )}
      </Q>
    </>
  );
}
