import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../../api";
import { ErrorBox, Q, toast } from "../../components/ui";

// "normal" sends the real actuals unchanged: the model is judged on clean data.
const SCENARIOS = ["normal", "level_shift", "promo_surge", "missing_data", "late_actuals", "holiday_shock", "new_series"];

/** Demo control panel (backend needs DEMO_MODE=true). */
export default function Simulator() {
  const qc = useQueryClient();
  const [scenario, setScenario] = useState("normal");
  const [speed, setSpeed] = useState(0);
  const [weeks, setWeeks] = useState(8);
  const [seed, setSeed] = useState(42);
  const st = useQuery({ queryKey: ["sim"], queryFn: () => api(`/mlops/simulator/status`), refetchInterval: (q) => ((q.state.data as any)?.running ? 2000 : false) });
  const start = useMutation({ mutationFn: () => post(`/mlops/simulator/start`, { scenario, speed, weeks, seed }), onSuccess: () => { toast("Simulator started"); qc.invalidateQueries({ queryKey: ["sim"] }); }, onError: (e: any) => toast(e.message, "error") });
  const stop = useMutation({ mutationFn: () => post(`/mlops/simulator/stop`), onSuccess: () => qc.invalidateQueries({ queryKey: ["sim"] }) });
  const reset = useMutation({
    mutationFn: () => post<any>(`/mlops/simulator/reset`),
    onSuccess: (r) => { toast(`Rewound to ${r.cutoff}`); qc.invalidateQueries(); },
    onError: (e: any) => toast(e.message, "error"),
  });
  // New weeks, metrics and alerts change every other page: drop all cached queries when a run ends.
  const running = Boolean((st.data as any)?.running);
  const wasRunning = useRef(running);
  useEffect(() => {
    if (wasRunning.current && !running) qc.invalidateQueries();
    wasRunning.current = running;
  }, [running, qc]);
  return (
    <>
      <h1>Simulator</h1>
      <p className="text-sm muted">
        Replays held-out weeks: forecast → actuals arrive → metrics update. Each run continues after the last simulated week.
        "normal" sends real data; the other scenarios inject faults to show monitoring at work. "Reset to start" rewinds to the seed cutoff.
      </p>
      <div className="card flex flex-wrap items-end gap-3 text-sm">
        <label>Scenario <select className="input" value={scenario} onChange={(e) => setScenario(e.target.value)}>{SCENARIOS.map((s) => <option key={s}>{s}</option>)}</select></label>
        <label>Weeks <input type="number" min={1} max={16} className="input w-16" value={weeks} onChange={(e) => setWeeks(Number(e.target.value))} /></label>
        <label>Seconds per week <input type="number" min={0} max={60} className="input w-16" value={speed} onChange={(e) => setSpeed(Number(e.target.value))} /></label>
        <label>Seed <input type="number" className="input w-20" value={seed} onChange={(e) => setSeed(Number(e.target.value))} /></label>
        <button className="btn" onClick={() => start.mutate()} disabled={(st.data as any)?.running}>Start</button>
        <button className="btn-ghost" onClick={() => stop.mutate()} disabled={!(st.data as any)?.running}>Stop</button>
        <button
          className="btn-ghost"
          disabled={running || reset.isPending}
          onClick={() => confirm("Delete all simulated weeks, their forecasts, metrics and alerts?") && reset.mutate()}
        >
          Reset to start
        </button>
      </div>
      <Q q={st}>
        {(s: any) => (
          <div className="card text-sm">
            <div>Status: <b>{s.running ? <><span className="dot breathe mr-1.5 bg-muted" aria-hidden="true" />running</> : "idle"}</b> {s.params && <span className="muted">({s.params.scenario}, {s.params.weeks} weeks)</span>}</div>
            {s.error && <ErrorBox error={{ message: s.error }} />}
            {s.summary && <pre className="mt-2 whitespace-pre-wrap text-xs">{JSON.stringify(s.summary, null, 1)}</pre>}
          </div>
        )}
      </Q>
    </>
  );
}
