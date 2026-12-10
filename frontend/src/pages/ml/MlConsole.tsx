import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import Registry from "./Registry";
import Accuracy from "./Accuracy";
import Drift from "./Drift";
import Quality from "./Quality";
import RunsLatency from "./RunsLatency";
import Retrain from "./Retrain";
import Alerts from "./Alerts";
import Simulator from "./Simulator";

const PAGES = [
  ["registry", "Model registry"], ["accuracy", "Accuracy"], ["drift", "Drift"], ["quality", "Data quality"],
  ["runs", "Runs & latency"], ["retrain", "Retrain / jobs"], ["alerts", "Alerts"], ["simulator", "Simulator"],
] as const;

/** ML-engineer area: technical metrics live here, not in the business app. */
export default function MlConsole() {
  return (
    <div className="flex gap-4">
      <nav className="w-44 shrink-0 space-y-1 text-sm" aria-label="ML console pages">
        <div className="mb-2 text-xs font-semibold uppercase text-slate-500">ML Console</div>
        {PAGES.map(([p, l]) => (
          <NavLink key={p} to={p} className={({ isActive }) => `block rounded px-2 py-1 ${isActive ? "bg-sky-100 font-semibold dark:bg-sky-900" : "hover:bg-slate-100 dark:hover:bg-slate-800"}`}>{l}</NavLink>
        ))}
      </nav>
      <section className="min-w-0 flex-1 space-y-4">
        <Routes>
          <Route index element={<Navigate to="registry" />} />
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
