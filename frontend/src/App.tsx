import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getKey, setKey } from "./api";
import Wizard from "./pages/Wizard";
import Results from "./pages/Results";
import Runs from "./pages/Runs";
import MlConsole from "./pages/ml/MlConsole";

function useDark() {
  const [dark, setDark] = useState(() => localStorage.getItem("dark") === "1");
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("dark", dark ? "1" : "0");
  }, [dark]);
  return [dark, setDark] as const;
}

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
        <div key={t.id} className={`card text-sm ${t.kind === "error" ? "border-red-400 text-red-700 dark:text-red-300" : ""}`}>
          {t.message}
        </div>
      ))}
    </div>
  );
}

export default function App() {
  const [dark, setDark] = useDark();
  const [key, setKeyState] = useState(getKey());
  const role = useRole(key);
  const qc = useQueryClient();
  const link = ({ isActive }: { isActive: boolean }) => `px-2 py-1 rounded ${isActive ? "bg-sky-100 dark:bg-sky-900 font-semibold" : ""}`;

  return (
    <div className="min-h-screen">
      <header className="flex flex-wrap items-center gap-3 border-b border-slate-200 bg-white px-4 py-2 dark:border-slate-700 dark:bg-slate-800">
        <span className="font-bold">📈 Forecast Service</span>
        <nav className="flex gap-1 text-sm" aria-label="Forecast app">
          <NavLink to="/new" className={link}>New forecast</NavLink>
          <NavLink to="/runs" className={link}>Saved runs</NavLink>
        </nav>
        {role.data === "ml_engineer" && (
          <nav className="flex gap-1 border-l border-slate-300 pl-3 text-sm dark:border-slate-600" aria-label="ML console">
            <NavLink to="/ml" className={link}>ML Console</NavLink>
          </nav>
        )}
        <div className="ml-auto flex items-center gap-2 text-sm">
          <label htmlFor="key" className="text-slate-500">API key</label>
          <input
            id="key"
            type="password"
            className="input w-40"
            defaultValue={key}
            onBlur={(e) => {
              setKey(e.target.value);
              setKeyState(e.target.value);
              qc.invalidateQueries();
            }}
          />
          <span className="text-xs text-slate-500">{role.data ?? (role.isError ? "invalid key" : "")}</span>
          <button className="btn-ghost" onClick={() => setDark(!dark)} aria-label="Toggle dark mode">
            {dark ? "☀" : "☾"}
          </button>
        </div>
      </header>
      <main className="mx-auto max-w-7xl p-4">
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
