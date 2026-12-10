import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { Empty, Kpi, Q } from "../../components/ui";

interface Retrain {
  job_id: string; status: string; candidate: string | null; decision: "promoted" | "rejected" | null; reason: string | null;
  candidate_wape: number | null; champion_wape: number | null; mlflow_run_id: string | null; mlflow_experiment_id: string | null;
}
interface Run {
  id: string; name: string; state: string; state_type: string; start_time: string | null; end_time: string | null;
  duration_s: number; parameters: Record<string, unknown>; retrain: Retrain | null;
}
interface Pipeline { available: boolean; prefect_ui?: string | null; mlflow_ui?: string | null; next_run: { expected_start_time: string } | null; runs: Run[] }

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—");
const dur = (s: number) => (s >= 60 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.round(s)} s`);
const wape = (v: number | null) => (v === null ? "—" : v.toFixed(4));

function StateBadge({ run }: { run: Run }) {
  const t = run.state_type;
  const cls = t === "COMPLETED" ? "badge-good" : ["FAILED", "CRASHED", "CANCELLED"].includes(t) ? "badge-bad" : "badge-quiet";
  return (
    <span className={cls}>
      {["RUNNING", "PENDING"].includes(t) && <span className="dot breathe bg-muted" aria-hidden="true" />}
      {run.state}
    </span>
  );
}

function Links({ run, p }: { run: Run; p: Pipeline }) {
  const r = run.retrain;
  return (
    <span className="flex gap-3 text-xs">
      {p.prefect_ui && <a href={`${p.prefect_ui}/runs/flow-run/${run.id}`} target="_blank" rel="noreferrer">Prefect</a>}
      {p.mlflow_ui && r?.mlflow_run_id && r.mlflow_experiment_id && (
        <a href={`${p.mlflow_ui}/#/experiments/${r.mlflow_experiment_id}/runs/${r.mlflow_run_id}`} target="_blank" rel="noreferrer">MLflow</a>
      )}
    </span>
  );
}

/** Latest retrain decision: candidate vs champion WAPE on the same recent weeks. */
function Decision({ run, p }: { run: Run; p: Pipeline }) {
  const r = run.retrain!;
  const promoted = r.decision === "promoted";
  return (
    <section className="card" aria-labelledby="decision">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id="decision" className="text-xl">Latest retrain</h2>
        {r.decision && <span className={promoted ? "badge-good" : "badge-quiet"}>{promoted ? "Candidate promoted" : "Champion kept"}</span>}
        <span className="muted text-sm">{when(run.start_time)} · {run.name}</span>
        <span className="ml-auto"><Links run={run} p={p} /></span>
      </div>
      <div className="mt-5 grid gap-6 sm:grid-cols-2">
        <div>
          <div className="muted text-xs font-semibold uppercase tracking-wide">Candidate WAPE</div>
          <div className={`numeral mt-2 text-6xl ${promoted ? "text-good" : ""}`}>{wape(r.candidate_wape)}</div>
          <div className="muted mt-2 text-xs">{r.candidate ?? "no candidate"}, trained without the last weeks it is judged on</div>
        </div>
        <div>
          <div className="muted text-xs font-semibold uppercase tracking-wide">Champion WAPE, same weeks</div>
          <div className={`numeral mt-2 text-6xl ${!promoted && r.decision ? "text-good" : ""}`}>{wape(r.champion_wape)}</div>
          <div className="muted mt-2 text-xs">the model that was serving forecasts</div>
        </div>
      </div>
      {r.reason && <p className="mt-4 text-sm">{r.reason}</p>}
    </section>
  );
}

export default function PipelinePage() {
  const q = useQuery({
    queryKey: ["pipeline"],
    queryFn: () => api<Pipeline>("/mlops/pipeline/runs"),
    refetchInterval: (query) => ((query.state.data as Pipeline | undefined)?.runs.some((r) => ["RUNNING", "PENDING"].includes(r.state_type)) ? 5000 : 30000),
  });
  return (
    <>
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <h1>Pipeline</h1>
          <p className="muted mt-1 text-sm">demand-pipeline in Prefect: ingest the next week, check alerts, retrain on degradation, promote the candidate if it beats the champion.</p>
        </div>
        {q.data?.available && (
          <div className="ml-auto flex gap-2">
            {q.data.prefect_ui && <a className="btn-ghost no-underline" href={q.data.prefect_ui} target="_blank" rel="noreferrer">Open Prefect</a>}
            {q.data.mlflow_ui && <a className="btn-ghost no-underline" href={q.data.mlflow_ui} target="_blank" rel="noreferrer">Open MLflow</a>}
          </div>
        )}
      </div>
      <Q q={q} h={300}>
        {(p) => {
          if (!p.available) return <Empty>The pipeline is not connected to this API (no PREFECT_API_URL). It runs on the server deployment.</Empty>;
          const last = p.runs[0];
          const lastRetrain = p.runs.find((r) => r.retrain);
          const promotions = p.runs.filter((r) => r.retrain?.decision === "promoted").length;
          return (
            <div className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-3">
                <Kpi label="Last run" value={last ? last.state : "—"} hint={last ? when(last.start_time) : "no runs yet"} tone={last?.state_type === "COMPLETED" ? "good" : last && ["FAILED", "CRASHED"].includes(last.state_type) ? "bad" : undefined} />
                <Kpi label="Next scheduled run" value={p.next_run ? new Date(p.next_run.expected_start_time).toLocaleTimeString(undefined, { timeStyle: "short" }) : "—"} hint={p.next_run ? when(p.next_run.expected_start_time) : "no schedule"} />
                <Kpi label="Promotions" value={promotions} hint={`by the pipeline, in the last ${p.runs.length} runs`} />
              </div>
              {lastRetrain && <Decision run={lastRetrain} p={p} />}
              {p.runs.length === 0 ? (
                <Empty>No pipeline runs yet. Start one in Prefect: Deployments → demand-pipeline/daily → Run.</Empty>
              ) : (
                <div className="card overflow-x-auto">
                  <h2 className="mb-3 text-xl">Runs</h2>
                  <table className="text-sm">
                    <thead><tr><th>Started</th><th>State</th><th>Duration</th><th>Scenario</th><th>Weeks</th><th>Retrain</th><th className="text-right">Candidate / champion WAPE</th><th>Open in</th></tr></thead>
                    <tbody>
                      {p.runs.map((r) => (
                        <tr key={r.id}>
                          <td className="whitespace-nowrap">{when(r.start_time)}</td>
                          <td><StateBadge run={r} /></td>
                          <td className="whitespace-nowrap">{dur(r.duration_s)}</td>
                          <td>{String(r.parameters.scenario ?? "normal")}</td>
                          <td>{String(r.parameters.weeks ?? 1)}</td>
                          <td>
                            {!r.retrain ? <span className="muted">no</span> : (
                              <span className={r.retrain.decision === "promoted" ? "badge-good" : "badge-quiet"}>
                                {r.retrain.decision === "promoted" ? "promoted" : r.retrain.decision === "rejected" ? "kept champion" : r.retrain.status}
                              </span>
                            )}
                          </td>
                          <td className="text-right">{r.retrain ? `${wape(r.retrain.candidate_wape)} / ${wape(r.retrain.champion_wape)}` : ""}</td>
                          <td><Links run={r} p={p} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          );
        }}
      </Q>
    </>
  );
}
