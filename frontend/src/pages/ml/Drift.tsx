import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { Chart } from "../../components/Chart";
import { Kpi, Q } from "../../components/ui";

export default function Drift() {
  const [weeks, setWeeks] = useState(8);
  const f = useQuery({ queryKey: ["drift-f", weeks], queryFn: () => api(`/mlops/drift/features?weeks=${weeks}`) });
  const t = useQuery({ queryKey: ["drift-t", weeks], queryFn: () => api(`/mlops/drift/target?weeks=${weeks}`) });
  return (
    <>
      <div className="flex items-center gap-3"><h1 className="text-xl font-semibold">Drift</h1>
        <label className="text-sm">recent window <select className="input" value={weeks} onChange={(e) => setWeeks(Number(e.target.value))}>
          {[4, 8, 12].map((w) => <option key={w} value={w}>{w} weeks</option>)}</select></label></div>
      <Q q={t}>
        {(d: any) => !d.available ? <div className="card text-sm">No champion reference yet.</div> : (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <Kpi label="Target PSI" value={d.psi?.toFixed(3) ?? "—"} tone={d.psi > 0.2 ? "bad" : "good"} hint="log1p(sales) vs training" />
              <Kpi label="Share above training max" value={`${((d.share_above_train_max ?? 0) * 100).toFixed(2)}%`} tone={d.share_above_train_max > 0 ? "bad" : "good"} />
              <Kpi label="Median level (log)" value={d.recent_quantiles.p50?.toFixed(2)} hint={`training ${d.train_quantiles.p50.toFixed(2)}`} />
              <Kpi label="Unseen series" value={d.unseen_series.length} tone={d.unseen_series.length ? "bad" : "good"} hint="store/family unknown to the model" />
            </div>
            {d.unseen_series.length > 0 && <div className="card text-sm">Unseen: {d.unseen_series.map((s: any) => `${s.store_nbr}/${s.family}`).join(", ")}</div>}
            <Chart title="Total weekly sales (recent window)" unit="units" csvRows={d.weekly_total} height={240}
              option={{ xAxis: { type: "category", data: d.weekly_total.map((w: any) => w.week) }, yAxis: { type: "value" }, series: [{ name: "sales", type: "line", data: d.weekly_total.map((w: any) => w.sales) }] }} />
          </>
        )}
      </Q>
      <Q q={f}>
        {(d: any) => {
          if (!d.features?.length) return <div className="card text-sm">No feature-store rows in the recent window.</div>;
          const top = d.features.slice(0, 25);
          return (
            <>
              <Chart title="PSI per feature (top 25)" unit="> 0.2 = notable drift" height={520} csvRows={d.features}
                option={{ grid: { left: 190, right: 30, top: 30, bottom: 30 }, tooltip: { trigger: "axis" },
                  xAxis: { type: "value" }, yAxis: { type: "category", data: [...top].reverse().map((r: any) => r.feature), axisLabel: { fontSize: 10 } },
                  series: [{ name: "PSI", type: "bar", data: [...top].reverse().map((r: any) => ({ value: r.psi, itemStyle: { color: r.psi > 0.2 ? "#D55E00" : "#0072B2" } })),
                    markLine: { symbol: "none", data: [{ xAxis: 0.2 }], lineStyle: { type: "dashed" } } }] }} />
              <div className="card overflow-auto text-sm">
                <table className="w-full"><thead><tr><th>Feature</th><th className="text-right">PSI</th><th className="text-right">KS</th><th className="text-right">ref mean</th><th className="text-right">recent mean</th><th className="text-right">importance</th></tr></thead>
                  <tbody>{d.features.map((r: any) => (
                    <tr key={r.feature} className={r.psi > 0.2 ? "text-orange-700 dark:text-orange-400" : ""}><td>{r.feature}</td><td className="text-right">{r.psi?.toFixed(3)}</td><td className="text-right">{r.ks?.toFixed(3)}</td>
                      <td className="text-right">{r.ref_mean?.toFixed(3)}</td><td className="text-right">{r.cur_mean?.toFixed(3)}</td><td className="text-right">{(r.importance * 100).toFixed(1)}%</td></tr>
                  ))}</tbody></table>
                <p className="mt-2 text-xs text-slate-500">Calendar features (holidays, week of year) drift naturally with the season; focus on important features.</p>
              </div>
            </>
          );
        }}
      </Q>
    </>
  );
}
