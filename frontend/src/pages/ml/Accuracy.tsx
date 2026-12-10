import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, qs } from "../../api";
import { Chart } from "../../components/Chart";
import { BAD } from "../../util";
import { Empty, Kpi, Q } from "../../components/ui";

export default function Accuracy() {
  const [version, setVersion] = useState("");
  const [scope, setScope] = useState<"all" | "family" | "store">("all");
  const [key, setKey] = useState("");
  const models = useQuery({ queryKey: ["models"], queryFn: () => api<any[]>("/mlops/models") });
  const q = useQuery({ queryKey: ["acc", version, scope, key], queryFn: () => api(`/mlops/metrics/accuracy${qs({ model_version: version, scope, key })}`) });
  const bias = useQuery({ queryKey: ["bias", version], queryFn: () => api(`/mlops/metrics/bias${qs({ model_version: version })}`) });
  return (
    <>
      <h1>Accuracy over time</h1>
      <div className="flex flex-wrap gap-3 text-sm">
        <label>Model <select className="input" value={version} onChange={(e) => setVersion(e.target.value)}>
          <option value="">champion</option>{models.data?.map((m) => <option key={m.version}>{m.version}</option>)}</select></label>
        <label>Scope <select className="input" value={scope} onChange={(e) => setScope(e.target.value as any)}>
          <option value="all">all series</option><option value="family">by family</option><option value="store">by store</option></select></label>
        {scope !== "all" && <label>{scope} <input className="input" value={key} onChange={(e) => setKey(e.target.value)} placeholder="empty = all" /></label>}
      </div>
      <Q q={q}>
        {(d: any) => {
          if (!d.rows.length) return <Empty>No evaluated weeks yet: metrics appear when actuals for forecast weeks arrive (n_days complete).</Empty>;
          const rows = scope === "all" ? d.rows : d.rows.filter((r: any) => !key || r.scope_key === key);
          const weeks = [...new Set(rows.map((r: any) => r.week))] as string[];
          const groups = scope === "all" ? [["all", rows]] : Object.entries(rows.reduce((g: any, r: any) => ((g[r.scope_key] ??= []).push(r), g), {}));
          const line = (metric: string, extra: any[] = []) => ({
            xAxis: { type: "category", data: weeks }, yAxis: { type: "value" },
            series: [
              // 4 groups + naive/threshold stay within the 5 palette colours
              ...groups.slice(0, 4).map(([name, rs]: any) => ({ name: scope === "all" ? metric : name, type: "line", data: weeks.map((w) => rs.find((r: any) => r.week === w)?.[metric] ?? null) })),
              ...extra,
            ],
          });
          const t = d.thresholds;
          // a real series (not a markLine): its legend colour matches and the y-axis grows to include it
          const mark = (y: number, name: string) => ({ name, type: "line", data: weeks.map(() => y), symbol: "none", color: BAD, lineStyle: { color: BAD, type: "dashed", width: 1 } });
          if (scope === "all" && weeks.length < 2) {
            const r = rows[0];
            return (
              <div className="space-y-2">
                <div className="grid gap-6 sm:grid-cols-4">
                  <Kpi label="WAPE" value={r.wape?.toFixed(4)} hint={`naive ${r.naive_wape?.toFixed(4)}`} tone={r.wape < r.naive_wape ? "good" : "bad"} />
                  <Kpi label="Relative MASE" value={r.rel_mase?.toFixed(3)} hint="below 1 = better than naive" tone={r.rel_mase < 1 ? "good" : "bad"} />
                  <Kpi label="MASE" value={r.mase?.toFixed(3)} hint="scale from training" />
                  <Kpi label="RMSLE" value={r.rmsle?.toFixed(3)} hint="log scale" />
                </div>
                <p className="muted text-sm">One evaluated week so far (ending {r.week}). Charts over time appear from the second week.</p>
              </div>
            );
          }
          return (
            <div className="grid gap-4 lg:grid-cols-2">
              <Chart title="WAPE (model vs naive)" unit="share" csvRows={rows} option={line("wape", [
                ...(scope === "all" ? [{ name: "naive WAPE", type: "line", data: weeks.map((w) => rows.find((r: any) => r.week === w)?.naive_wape ?? null), lineStyle: { type: "dotted" } }] : []),
                ...(d.val_wape ? [mark(d.val_wape * t.wape_ratio, `alert: ${t.wape_ratio}× validation WAPE`)] : []),
              ]) as any} />
              <Chart title="Relative MASE (model MAE / naive MAE)" unit="ratio, <1 = better than naive" csvRows={rows} option={line("rel_mase", [mark(t.rel_mase, "alert threshold")]) as any} />
              <Chart title="MASE (scale from training)" unit="ratio" csvRows={rows} option={line("mase") as any} />
              <Chart title="RMSLE" unit="log scale" csvRows={rows} option={line("rmsle") as any} />
            </div>
          );
        }}
      </Q>
      <Q q={bias}>
        {(b: any) => b.overall.length >= 2 ? (
          <Chart title="Bias over time" unit="(Σforecast − Σactual) / Σactual" csvRows={b.overall}
            option={{ xAxis: { type: "category", data: b.overall.map((p: any) => p.week) }, yAxis: { type: "value" },
              series: [{ name: "all", type: "line", data: b.overall.map((p: any) => p.bias), markArea: { itemStyle: { color: "rgba(11,122,59,0.07)" }, data: [[{ yAxis: -0.05 }, { yAxis: 0.05 }]] } },
                ...b.by_family.slice(0, 4).map(  // 1 + 4 series = the 5 palette colours, never cycled
                (f: any) => ({ name: f.family, type: "line", data: f.points.map((p: any) => p.bias), lineStyle: { width: 1 }, showSymbol: false }))] }} />
        ) : null}
      </Q>
    </>
  );
}
