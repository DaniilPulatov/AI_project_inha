import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getKey, setKey } from "./api";
import Wizard from "./pages/Wizard";
import Results from "./pages/Results";
import Runs from "./pages/Runs";
import MlConsole from "./pages/ml/MlConsole";

/** The role comes from the API key: a key that can read /mlops/models is an ML engineer. */
function useRole(key: string) {
  return useQuery({
    queryKey: ["role", key],
    queryFn: async () => {
      try {
        await api("/mlops/models");
        return "ml_engineer";
      } catch (e: any) {
        if (e.status === 403) return "user";
        throw e;
      }
    },
    enabled: !!key,
    retry: false,
  });
}

function Toasts() {
  const [items, setItems] = useState<{ id: number; message: string; kind: string }[]>([]);
  useEffect(() => {
    const on = (e: Event) => {
      const d = (e as CustomEvent).detail;
      const id = Date.now() + Math.random();
      setItems((x) => [...x, { id, ...d }]);
      setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), 5000);
    };
    window.addEventListener("toast", on);
    return () => window.removeEventListener("toast", on);
  }, []);
  return (
    <div className="fixed bottom-4 right-4 z-50 space-y-2" aria-live="polite">
      {items.map((t) => (
        <div key={t.id} className={`border bg-paper px-4 py-3 text-sm ${t.kind === "error" ? "border-bad text-bad" : "border-ink"}`}>
          {t.message}
        </div>
      ))}
    </div>
  );
}

export default function App() {
  const [key, setKeyState] = useState(getKey());
  const role = useRole(key);
  const qc = useQueryClient();
  const link = ({ isActive }: { isActive: boolean }) =>
    `-mb-px border-b-2 py-4 no-underline transition-colors ${isActive ? "border-accent font-semibold text-ink" : "border-transparent text-muted hover:text-ink"}`;

  return (
    <div className="min-h-screen">
      <header className="flex flex-wrap items-center gap-8 border-b border-ink px-8">
        <span className="text-xl font-bold tracking-tight">DemandOps</span>
        <nav className="flex gap-6 text-sm" aria-label="Forecast app">
          <NavLink to="/new" className={link}>New forecast</NavLink>
          <NavLink to="/runs" className={link}>Saved runs</NavLink>
        </nav>
        {role.data === "ml_engineer" && (
          <nav className="flex gap-6 border-l border-rule pl-8 text-sm" aria-label="ML console">
            <NavLink to="/ml" className={link}>ML Console</NavLink>
          </nav>
        )}
        <div className="ml-auto flex items-center gap-2 text-sm">
          <label htmlFor="key" className="muted">API key</label>
          <input
            id="key"
            type="password"
            className="input w-44"
            defaultValue={key}
            onBlur={(e) => {
              setKey(e.target.value);
              setKeyState(e.target.value);
              qc.invalidateQueries();
            }}
          />
          {(role.data || role.isError) && (
            <span className={role.isError ? "badge-bad" : "badge-quiet"}>{role.data === "ml_engineer" ? "ML engineer" : role.data ?? "invalid key"}</span>
          )}
        </div>
      </header>
      <main className="mx-auto max-w-7xl space-y-6 px-8 py-10">
        {!key ? (
          <div className="card">Enter your API key (top right) to start. Ask the admin for one (see API_KEYS in .env).</div>
        ) : (
          <Routes>
            <Route path="/" element={<Navigate to="/new" />} />
            <Route path="/new" element={<Wizard />} />
            <Route path="/runs" element={<Runs />} />
            <Route path="/results/:runId" element={<Results />} />
            <Route path="/ml/*" element={role.data === "ml_engineer" ? <MlConsole /> : <div className="card">The ML Console needs an ML-engineer key.</div>} />
          </Routes>
        )}
      </main>
      <Toasts />
    </div>
  );
}
