import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { Chart } from "../../components/Chart";
import { Kpi, Q } from "../../components/ui";

export default function Quality() {
  const q = useQuery({ queryKey: ["quality"], queryFn: () => api(`/mlops/quality/data?weeks=12`) });
  return (
    <>
      <h1 className="text-xl font-semibold">Data quality</h1>
      <Q q={q}>
        {(d: any) => !d.available ? <div className="card text-sm">No data loaded.</div> : (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <Kpi label="Latest week" value={d.latest_week} />
              <Kpi label="Expected series" value={d.expected_series} />
              <Kpi label="Duplicate rows (last 50 loads)" value={d.duplicates_last_50_ingests} tone={d.duplicates_last_50_ingests ? "bad" : "good"} />
              <Kpi label="Late rows (last 50 loads)" value={d.late_rows_last_50_ingests} tone={d.late_rows_last_50_ingests ? "bad" : "good"} hint="rows for weeks already forecast" />
            </div>
            <Chart title="Missing and incomplete series per week" unit="series" csvRows={d.weeks}
              option={{ xAxis: { type: "category", data: d.weeks.map((w: any) => w.week) }, yAxis: { type: "value" },
                series: [{ name: "missing", type: "bar", stack: "a", data: d.weeks.map((w: any) => w.missing_series) }, { name: "incomplete", type: "bar", stack: "a", data: d.weeks.map((w: any) => w.incomplete_series) }] }} />
            <div className="grid gap-4 md:grid-cols-2">
              <div className="card max-h-96 overflow-auto text-sm"><h3 className="mb-2 font-semibold">NaN share at inference (latest run) vs training</h3>
                <table className="w-full"><thead><tr><th>Feature</th><th className="text-right">latest run</th><th className="text-right">training</th></tr></thead>
                  <tbody>{d.nan_shares.map((r: any) => <tr key={r.feature}><td>{r.feature}</td><td className="text-right">{(r.nan_share * 100).toFixed(1)}%</td><td className="text-right">{r.train_nan_share === null ? "—" : `${(r.train_nan_share * 100).toFixed(1)}%`}</td></tr>)}</tbody></table></div>
              <div className="card max-h-96 overflow-auto text-sm"><h3 className="mb-2 font-semibold">Ingestion log</h3>
                <table className="w-full"><thead><tr><th>Time</th><th>Kind</th><th className="text-right">Rows</th><th className="text-right">Dup.</th><th className="text-right">Late</th><th>Dates</th></tr></thead>
                  <tbody>{d.ingestion_log.map((i: any) => <tr key={i.id}><td>{new Date(i.ts).toLocaleString()}</td><td>{i.kind}</td><td className="text-right">{i.n_rows}</td><td className="text-right">{i.n_duplicates}</td><td className="text-right">{i.late_rows}</td><td>{i.min_date} … {i.max_date}</td></tr>)}</tbody></table></div>
            </div>
          </>
        )}
      </Q>
    </>
  );
}
