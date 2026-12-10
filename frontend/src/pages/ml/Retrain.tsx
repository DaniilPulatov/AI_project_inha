import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../../api";
import { ErrorBox, Q, toast } from "../../components/ui";

const SHOW = ["wape", "rel_mase", "mase", "rmsle", "bias"];

export default function Retrain() {
  const qc = useQueryClient();
  const [trainEnd, setTrainEnd] = useState("");
  const [windowWeeks, setWindowWeeks] = useState("");
  const [weeksVal, setWeeksVal] = useState(8);
  const [jobId, setJobId] = useState<string | null>(() => localStorage.getItem("lastJob"));

  const start = useMutation({
    mutationFn: () => post<{ job_id: string }>("/mlops/jobs/retrain", { train_end: trainEnd || null, window_weeks: windowWeeks ? Number(windowWeeks) : null, weeks_val: weeksVal }),
    onSuccess: (r) => { setJobId(r.job_id); localStorage.setItem("lastJob", r.job_id); toast(`Retrain job ${r.job_id.slice(0, 8)} started`); },
    onError: (e: any) => toast(e.message, "error"),
  });
  const job = useQuery({
    queryKey: ["job", jobId], queryFn: () => api(`/mlops/jobs/${jobId}`), enabled: !!jobId,
    refetchInterval: (q) => (["queued", "running"].includes((q.state.data as any)?.status) ? 3000 : false),
  });
  const compare = useMutation({ mutationFn: () => post("/mlops/jobs/compare", { weeks: 8 }), onError: (e: any) => toast(e.message, "error") });
  const promote = useMutation({
    mutationFn: (v: string) => post(`/mlops/models/${v}/promote`),
    onSuccess: (r: any) => { toast(`${r.version} promoted to champion`); qc.invalidateQueries(); },
    onError: (e: any) => toast(e.message, "error"),
  });

  const j: any = job.data;
  const cmp = compare.data as any ?? j?.result?.comparison;
  const candidate = j?.result?.version ?? cmp?.versions?.candidate;
  return (
    <>
      <h1>Retrain / jobs</h1>
      <div className="card flex flex-wrap items-end gap-3 text-sm">
        <label>Train until (Sunday, empty = all data)<input type="date" className="input ml-1" value={trainEnd} onChange={(e) => setTrainEnd(e.target.value)} /></label>
        <label>Window (weeks, empty = all)<input className="input ml-1 w-20" value={windowWeeks} onChange={(e) => setWindowWeeks(e.target.value)} /></label>
        <label>Validation weeks<input type="number" min={2} max={26} className="input ml-1 w-16" value={weeksVal} onChange={(e) => setWeeksVal(Number(e.target.value))} /></label>
        <button className="btn" onClick={() => start.mutate()} disabled={start.isPending || ["queued", "running"].includes(j?.status)}>Start retrain</button>
        <button className="btn-ghost" onClick={() => compare.mutate()} disabled={compare.isPending}>{compare.isPending ? "Comparing…" : "Compare newest candidate vs champion"}</button>
      </div>
      {jobId && (
        <Q q={job}>
          {(j: any) => (
            <div className="card text-sm">
              <div>Job <b>{j.job_id.slice(0, 8)}</b>: <b>{j.status}</b> {j.status === "running" && <span className="muted ml-2"><span className="dot breathe mr-1.5 bg-muted" aria-hidden="true" />training takes a few minutes</span>}</div>
              {j.result?.version && <div>Candidate: <b>{j.result.version}</b></div>}
              <details className="mt-2"><summary className="cursor-pointer">Logs</summary><pre className="max-h-64 overflow-auto whitespace-pre-wrap text-xs">{j.logs}</pre></details>
            </div>
          )}
        </Q>
      )}
      {compare.isError && <ErrorBox error={compare.error} />}
      {cmp && (
        <div className="card text-sm">
          <h3 className="mb-2 font-semibold">Same holdout: {cmp.holdout.start} → {cmp.holdout.end}</h3>
          <table><thead><tr><th>Metric</th>{["candidate", "champion", "naive"].filter((k) => cmp[k]).map((k) => <th key={k} className="text-right">{k}{cmp.versions?.[k] ? ` (${cmp.versions[k]})` : ""}</th>)}</tr></thead>
            <tbody>{SHOW.map((m) => <tr key={m}><td>{m}</td>{["candidate", "champion", "naive"].filter((k) => cmp[k]).map((k) => <td key={k} className="text-right">{cmp[k][m] ?? "—"}</td>)}</tr>)}</tbody></table>
          {cmp.seen_holdout && Object.entries(cmp.seen_holdout).some(([, v]) => v) && (
            <p className="mt-2 text-xs text-bad">Note: {Object.entries(cmp.seen_holdout).filter(([, v]) => v).map(([k]) => k).join(", ")} was trained on these weeks, so its score here is optimistic.</p>
          )}
          {cmp.candidate_better !== undefined && <p className="mt-2">{cmp.candidate_better ? <span className="badge-good">Candidate has lower WAPE than the champion</span> : <span className="badge-quiet">Champion is still better (lower WAPE)</span>}</p>}
          {candidate && <button className="btn mt-2" onClick={() => promote.mutate(candidate)}>Promote {candidate}</button>}
        </div>
      )}
    </>
  );
}
