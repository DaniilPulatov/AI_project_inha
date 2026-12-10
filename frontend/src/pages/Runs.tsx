import { useState } from "react";
import { Link } from "react-router-dom";
import { useQueries, useQuery } from "@tanstack/react-query";
import { api, type ForecastRun } from "../api";
import { Chart } from "../components/Chart";
import { Empty, Q } from "../components/ui";
import { fmt, pct } from "../util";

/** Past forecasts, and a side-by-side comparison of two runs. */
export default function Runs() {
  const q = useQuery({ queryKey: ["runs"], queryFn: () => api<{ runs: ForecastRun[] }>("/forecast?limit=200") });
  const [pick, setPick] = useState<string[]>([]);
  const toggle = (id: string) => setPick((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p.slice(-1), id]));
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Saved runs</h1>
      <Q q={q}>
        {(d) =>
          !d.runs.length ? <Empty>No forecasts yet. <Link className="underline" to="/new">Create one</Link>.</Empty> : (
            <div className="card overflow-auto">
              <table className="w-full text-sm">
                <thead><tr><th>Compare</th><th>Created</th><th>Target week</th><th>Series</th><th>Model</th><th>By</th><th /></tr></thead>
                <tbody>
                  {d.runs.map((r) => (
                    <tr key={r.run_id} className="border-t border-slate-100 dark:border-slate-700">
                      <td><input type="checkbox" aria-label={`compare ${r.run_id}`} checked={pick.includes(r.run_id)} onChange={() => toggle(r.run_id)} /></td>
                      <td>{new Date(r.created_at).toLocaleString()}</td><td>{r.target_week}</td><td>{r.n_series}</td><td>{r.model_version}</td><td>{r.requested_by}</td>
                      <td><Link className="text-sky-700 underline dark:text-sky-400" to={`/results/${r.run_id}`}>open</Link></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </Q>
      {pick.length === 2 ? <Compare a={pick[0]} b={pick[1]} /> : <p className="text-sm text-slate-500">Tick two runs to compare them.</p>}
    </div>
  );
}

function Compare({ a, b }: { a: string; b: string }) {
  const [qa, qb] = useQueries({ queries: [a, b].map((id) => ({ queryKey: ["run", id], queryFn: () => api<ForecastRun>(`/forecast/${id}`) })) });
  if (!qa.data || !qb.data) return <Q q={qa.data ? qb : qa}>{() => null}</Q>;
  const A = qa.data, B = qb.data;
  const key = (i: { store_nbr: number; family: string }) => `${i.store_nbr}|${i.family}`;
  const bmap = new Map(B.items.map((i) => [key(i), i.prediction]));
  const fam = new Map<string, { a: number; b: number }>();
  A.items.forEach((i) => {
    const bv = bmap.get(key(i));
    if (bv === undefined) return;
    const f = fam.get(i.family) ?? { a: 0, b: 0 };
    f.a += i.prediction; f.b += bv; fam.set(i.family, f);
  });
  const rows = [...fam.entries()].map(([family, v]) => ({ family, run_a: Math.round(v.a), run_b: Math.round(v.b), diff_pct: v.a ? Math.round((1000 * (v.b - v.a)) / v.a) / 10 : null }));
  const ta = rows.reduce((s, r) => s + r.run_a, 0), tb = rows.reduce((s, r) => s + r.run_b, 0);
  return (
    <div className="space-y-2">
      <div className="card text-sm">
        A: {A.target_week} ({A.model_version}) total {fmt(ta)} · B: {B.target_week} ({B.model_version}) total {fmt(tb)} · difference {pct(ta ? (100 * (tb - ta)) / ta : null)}
        <span className="ml-2 text-slate-500">(only series present in both runs)</span>
      </div>
      <Chart title="Run A vs run B by family" unit="units" csvRows={rows} height={400}
        option={{ grid: { left: 60, right: 20, top: 40, bottom: 120 }, xAxis: { type: "category", data: rows.map((r) => r.family), axisLabel: { rotate: 45, fontSize: 10 } }, yAxis: { type: "value" },
          series: [{ name: "run A", type: "bar", data: rows.map((r) => r.run_a) }, { name: "run B", type: "bar", data: rows.map((r) => r.run_b) }] }} />
    </div>
  );
}
