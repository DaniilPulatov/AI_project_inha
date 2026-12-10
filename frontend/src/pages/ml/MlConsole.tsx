import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import Registry from "./Registry";
import Accuracy from "./Accuracy";
import Drift from "./Drift";
import Quality from "./Quality";
import RunsLatency from "./RunsLatency";
import Retrain from "./Retrain";
import Alerts from "./Alerts";
import Simulator from "./Simulator";
import Pipeline from "./Pipeline";

const PAGES = [
  ["pipeline", "Pipeline"], ["registry", "Model registry"], ["accuracy", "Accuracy"], ["drift", "Drift"], ["quality", "Data quality"],
  ["runs", "Runs & latency"], ["retrain", "Retrain / jobs"], ["alerts", "Alerts"], ["simulator", "Simulator"],
] as const;

/** ML-engineer area: technical metrics live here, not in the business app. */
export default function MlConsole() {
  return (
    <div className="flex gap-10">
      <nav className="w-52 shrink-0 space-y-0.5 border-t-2 border-ink pt-3 text-sm" aria-label="ML console pages">
        <div className="muted mb-3 text-xs font-semibold uppercase tracking-wider">ML Console</div>
        {PAGES.map(([p, l], i) => (
          <NavLink key={p} to={p} className={({ isActive }) => `flex gap-3 border-l-2 py-1.5 pl-3 no-underline transition-colors ${isActive ? "border-accent font-semibold text-ink" : "border-transparent text-muted hover:text-ink"}`}>
            <span className="index w-5">{String(i + 1).padStart(2, "0")}</span>{l}
          </NavLink>
        ))}
      </nav>
      <section className="min-w-0 flex-1 space-y-4">
        <Routes>
          <Route index element={<Navigate to="pipeline" />} />
          <Route path="pipeline" element={<Pipeline />} />
          <Route path="registry" element={<Registry />} />
          <Route path="accuracy" element={<Accuracy />} />
          <Route path="drift" element={<Drift />} />
          <Route path="quality" element={<Quality />} />
          <Route path="runs" element={<RunsLatency />} />
          <Route path="retrain" element={<Retrain />} />
          <Route path="alerts" element={<Alerts />} />
          <Route path="simulator" element={<Simulator />} />
        </Routes>
      </section>
    </div>
  );
}
