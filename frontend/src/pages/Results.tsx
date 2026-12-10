import { useMemo, useState } from "react";
import { useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, qs, type ForecastItem, type ForecastRun } from "../api";
import { Chart } from "../components/Chart";
import { Empty, Kpi, Q, Tabs } from "../components/ui";
import { downloadCsv, downloadXls, fmt, pct } from "../util";

type Tab = "overview" | "explorer" | "movers" | "season" | "why" | "quality" | "planning";
const TABS: { id: Tab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "explorer", label: "Series explorer" },
  { id: "movers", label: "Movers & anomalies" },
  { id: "season", label: "Seasonality & calendar" },
  { id: "why", label: "Why this forecast" },
  { id: "quality", label: "Forecast quality" },
  { id: "planning", label: "Planning" },
];

export default function Results() {
  const { runId = "" } = useParams();
  const [tab, setTab] = useState<Tab>("overview");
  const [series, setSeries] = useState<{ store_nbr: number; family: string } | null>(null);
  const runQ = useQuery({ queryKey: ["run", runId], queryFn: () => api<ForecastRun>(`/forecast/${runId}`) });
  const ovQ = useQuery({ queryKey: ["overview", runId], queryFn: () => api(`/dashboards/overview${qs({ run_id: runId })}`) });

  const pick = (s: { store_nbr: number; family: string }) => {
    setSeries(s);
    setTab("explorer");
  };
  const current = series ?? (runQ.data?.items[0] ? { store_nbr: runQ.data.items[0].store_nbr, family: runQ.data.items[0].family } : null);

  return (
    <div className="space-y-4">
      <Q q={runQ}>
        {(r) => (
          <h1 className="text-xl font-semibold">
            Forecast for the week ending {r.target_week}
            <span className="ml-2 text-sm font-normal text-slate-500">run {r.run_id.slice(0, 8)} · model {r.model_version}</span>
          </h1>
        )}
      </Q>
      <Q q={ovQ}>
        {(o: any) => (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Kpi label="Total forecast" value={fmt(o.kpis.total_forecast)} hint="units, all selected series" />
            <Kpi label="vs last week" value={pct(o.kpis.change_vs_last_week_pct)} hint={`last week ${fmt(o.kpis.last_week)}`}
              tone={o.kpis.change_vs_last_week_pct >= 0 ? "good" : "bad"} />
            <Kpi label="vs same week last year" value={pct(o.kpis.change_vs_last_year_pct)} hint={`last year ${fmt(o.kpis.same_week_last_year)}`} />
            <Kpi label="Series" value={o.kpis.n_series} />
          </div>
        )}
      </Q>
      <Tabs tabs={TABS} value={tab} onChange={setTab} />
      {tab === "overview" && <Overview q={ovQ} />}
      {tab === "explorer" && current && <Explorer runId={runId} s={current} items={runQ.data?.items ?? []} onPick={setSeries} />}
      {tab === "movers" && <Movers runId={runId} onPick={pick} />}
      {tab === "season" && <Season s={current} />}
      {tab === "why" && current && <Why runId={runId} s={current} items={runQ.data?.items ?? []} onPick={setSeries} />}
      {tab === "quality" && <Quality />}
      {tab === "planning" && <Planning runId={runId} />}
      <Q q={runQ}>{(r) => <ForecastTable items={r.items} runId={r.run_id} onPick={pick} />}</Q>
    </div>
  );
}

function Overview({ q }: { q: any }) {
  return (
    <Q q={q}>
      {(o: any) => (
        <div className="grid gap-4 md:grid-cols-2">
          <Chart title="Forecast by product family" unit="units" csvRows={o.by_family.x.map((x: string, i: number) => ({ family: x, forecast: o.by_family.series[0].y[i], last_week: o.by_family.series[1].y[i] }))}
            option={{ xAxis: { type: "category", data: o.by_family.x, axisLabel: { rotate: 45, fontSize: 10 } }, yAxis: { type: "value" }, grid: { bottom: 110, left: 60, right: 20, top: 40 },
              series: o.by_family.series.map((s: any) => ({ name: s.name, type: "bar", data: s.y })) }} height={380} />
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3">
              <MoverList title="Rising families" rows={o.top_rising} />
              <MoverList title="Falling families" rows={o.top_falling} />
            </div>
            <Chart title="Forecast by store type" unit="units" csvRows={o.by_store_type.x.map((x: string, i: number) => ({ type: x, forecast: o.by_store_type.y[i] }))}
              option={{ xAxis: { type: "category", data: o.by_store_type.x }, yAxis: { type: "value" }, series: [{ name: "forecast", type: "bar", data: o.by_store_type.y }] }} height={200} />
            <Chart title="Forecast by store cluster" unit="units" csvRows={o.by_cluster.x.map((x: string, i: number) => ({ cluster: x, forecast: o.by_cluster.y[i] }))}
              option={{ xAxis: { type: "category", data: o.by_cluster.x }, yAxis: { type: "value" }, series: [{ name: "forecast", type: "bar", data: o.by_cluster.y }] }} height={200} />
          </div>
        </div>
      )}
    </Q>
  );
}

function MoverList({ title, rows }: { title: string; rows: { family: string; change_pct: number }[] }) {
  return (
    <div className="card text-sm">
      <div className="mb-1 font-semibold">{title}</div>
      {rows.length ? rows.map((r) => <div key={r.family} className="flex justify-between"><span>{r.family}</span><span>{pct(r.change_pct)}</span></div>) : <span className="text-slate-500">none</span>}
    </div>
  );
}

function SeriesPicker({ s, items, onPick }: { s: { store_nbr: number; family: string }; items: ForecastItem[]; onPick: (s: any) => void }) {
  return (
    <label className="text-sm">
      Series{" "}
      <select className="input" value={`${s.store_nbr}|${s.family}`} onChange={(e) => { const [a, b] = e.target.value.split("|"); onPick({ store_nbr: Number(a), family: b }); }}>
        {items.map((i) => <option key={`${i.store_nbr}|${i.family}`} value={`${i.store_nbr}|${i.family}`}>Store {i.store_nbr} · {i.family}</option>)}
      </select>
    </label>
  );
}

function Explorer({ runId, s, items, onPick }: { runId: string; s: { store_nbr: number; family: string }; items: ForecastItem[]; onPick: (s: any) => void }) {
  const q = useQuery({ queryKey: ["explorer", runId, s], queryFn: () => api(`/dashboards/series-explorer${qs({ run_id: runId, ...s, weeks: 52 })}`) });
  return (
    <div className="space-y-2">
      <SeriesPicker s={s} items={items} onPick={onPick} />
      <Q q={q} h={360}>
        {(d: any) => {
          const x = [...d.x, d.forecast.week];
          const fc = x.map((w: string) => (w === d.forecast.week ? d.forecast.value : null));
          fc[x.length - 2] = d.actual[d.actual.length - 1];  // connect the line to the last actual
          const band = x.map((w: string) => (w === d.forecast.week ? [d.forecast.lower, d.forecast.upper] : null));
          return (
            <Chart title={`Store ${d.store_nbr} · ${d.family}: history and forecast`} unit="units / week" height={380}
              csvRows={d.x.map((w: string, i: number) => ({ week: w, actual: d.actual[i], last_year: d.last_year[i], roll4: d.roll4_mean[i], roll12: d.roll12_mean[i] }))}
              option={{
                xAxis: { type: "category", data: x }, yAxis: { type: "value" },
                series: [
                  { name: "actual", type: "line", data: d.actual, showSymbol: false },
                  { name: "same week last year", type: "line", data: d.last_year, showSymbol: false, lineStyle: { type: "dotted" } },
                  { name: "4-week mean", type: "line", data: d.roll4_mean, showSymbol: false, lineStyle: { width: 1 } },
                  { name: "12-week mean", type: "line", data: d.roll12_mean, showSymbol: false, lineStyle: { width: 1 } },
                  { name: "forecast", type: "line", data: fc, symbolSize: 8, lineStyle: { type: "dashed", width: 2 } },
                  { name: "80% range", type: "custom", data: band.map((b: any, i: number) => (b && b[0] !== null ? [i, b[0], b[1]] : null)).filter(Boolean),
                    renderItem: (_: any, api: any) => {
                      const lo = api.coord([api.value(0), api.value(1)]), hi = api.coord([api.value(0), api.value(2)]);
                      return { type: "line", shape: { x1: lo[0], y1: lo[1], x2: hi[0], y2: hi[1] }, style: { stroke: "#D55E00", lineWidth: 6, opacity: 0.4 } };
                    } } as any,
                ],
              }} />
          );
        }}
      </Q>
    </div>
  );
}

function MoverTable({ rows, onPick }: { rows: any[]; onPick: (s: any) => void }) {
  return (
    <table className="w-full text-sm">
      <thead><tr><th>Store</th><th>Family</th><th className="text-right">Forecast</th><th className="text-right">Last week</th><th className="text-right">Change</th><th>Flags</th></tr></thead>
      <tbody>
        {rows.map((r) => (
          <tr key={`${r.store_nbr}${r.family}`} className="cursor-pointer hover:bg-slate-100 dark:hover:bg-slate-700" onClick={() => onPick(r)}>
            <td>{r.store_nbr}</td><td>{r.family}</td><td className="text-right">{fmt(r.forecast)}</td><td className="text-right">{fmt(r.last_week)}</td>
            <td className="text-right">{pct(r.change_pct)}</td>
            <td>{r.unusual && "⚠ unusual "}{r.sparse && "sparse "}{r.new && "new"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Movers({ runId, onPick }: { runId: string; onPick: (s: any) => void }) {
  const q = useQuery({ queryKey: ["movers", runId], queryFn: () => api(`/dashboards/movers${qs({ run_id: runId })}`) });
  return (
    <Q q={q}>
      {(d: any) => (
        <div className="grid gap-4 md:grid-cols-2">
          <div className="card"><h3 className="mb-2 font-semibold">Largest changes (units)</h3><MoverTable rows={d.largest_abs_change} onPick={onPick} /></div>
          <div className="card"><h3 className="mb-2 font-semibold">Largest changes (%)</h3><MoverTable rows={d.largest_pct_change} onPick={onPick} /></div>
          <div className="card"><h3 className="mb-2 font-semibold">Unusual forecasts</h3>{d.unusual.length ? <MoverTable rows={d.unusual} onPick={onPick} /> : <span className="text-sm text-slate-500">none</span>}</div>
          <div className="card"><h3 className="mb-2 font-semibold">Sparse or new series (less reliable)</h3>{d.sparse_or_new.length ? <MoverTable rows={d.sparse_or_new} onPick={onPick} /> : <span className="text-sm text-slate-500">none</span>}</div>
        </div>
      )}
    </Q>
  );
}

function Season({ s }: { s: { store_nbr: number; family: string } | null }) {
  const [by, setBy] = useState<"family" | "store">("family");
  const params = by === "family" ? { family: s?.family } : { store_nbr: s?.store_nbr };
  const q = useQuery({ queryKey: ["season", params], queryFn: () => api(`/dashboards/seasonality${qs(params)}`), enabled: !!s });
  const imp = useQuery({ queryKey: ["impact"], queryFn: () => api(`/dashboards/holiday-promo-impact`) });
  return (
    <div className="space-y-4">
      <label className="text-sm">Pattern for{" "}
        <select className="input" value={by} onChange={(e) => setBy(e.target.value as any)}>
          <option value="family">family {s?.family}</option><option value="store">store {s?.store_nbr}</option>
        </select>
      </label>
      <Q q={q}>
        {(d: any) => (
          <div className="grid gap-4 md:grid-cols-2">
            <Chart title="Average sales by week of year" unit="units / week" csvRows={d.week_of_year.x.map((x: number, i: number) => ({ week_of_year: x, sales: d.week_of_year.y[i] }))}
              option={{ xAxis: { type: "category", data: d.week_of_year.x }, yAxis: { type: "value" }, series: [{ name: "avg sales", type: "line", data: d.week_of_year.y }] }} />
            <Chart title="Average sales by month" unit="units / week" csvRows={d.month.x.map((x: number, i: number) => ({ month: x, sales: d.month.y[i] }))}
              option={{ xAxis: { type: "category", data: d.month.x }, yAxis: { type: "value" }, series: [{ name: "avg sales", type: "bar", data: d.month.y }] }} />
            <div className="card text-sm">
              <h3 className="mb-2 font-semibold">Upcoming holidays & events</h3>
              {d.upcoming_holidays.length ? d.upcoming_holidays.map((h: any) => <div key={h.date + h.description}>{h.date} · {h.description} <span className="text-slate-500">({h.type})</span></div>) : <span className="text-slate-500">none in the next weeks</span>}
            </div>
          </div>
        )}
      </Q>
      <Q q={imp}>
        {(d: any) => (
          <Chart title="Typical uplift: holiday weeks and promotion weeks" unit="% vs other weeks" height={420}
            csvRows={d.families}
            option={{ grid: { left: 60, right: 20, top: 40, bottom: 120 }, xAxis: { type: "category", data: d.families.map((f: any) => f.family), axisLabel: { rotate: 45, fontSize: 10 } }, yAxis: { type: "value" },
              series: [{ name: "holiday weeks", type: "bar", data: d.families.map((f: any) => f.holiday_uplift_pct) }, { name: "promotion weeks", type: "bar", data: d.families.map((f: any) => f.promo_uplift_pct) }] }} />
        )}
      </Q>
    </div>
  );
}

function Why({ runId, s, items, onPick }: { runId: string; s: { store_nbr: number; family: string }; items: ForecastItem[]; onPick: (s: any) => void }) {
  const q = useQuery({ queryKey: ["why", runId, s], queryFn: () => api(`/dashboards/explain${qs({ run_id: runId, ...s })}`) });
  return (
    <div className="space-y-2">
      <SeriesPicker s={s} items={items} onPick={onPick} />
      <Q q={q}>
        {(d: any) => {
          const rows = [...d.drivers].reverse();
          return (
            <Chart title="What moved this forecast up or down" unit="% effect on the forecast" height={360} csvRows={d.drivers}
              option={{ grid: { left: 200, right: 30, top: 30, bottom: 30 }, tooltip: { trigger: "item", formatter: (p: any) => `${rows[p.dataIndex].label}: ${pct(p.value)}` },
                xAxis: { type: "value" }, yAxis: { type: "category", data: rows.map((r: any) => r.label) },
                series: [{ type: "bar", data: rows.map((r: any) => ({ value: r.effect_pct, itemStyle: { color: r.effect_pct >= 0 ? "#0072B2" : "#D55E00" } })) }] }} />
          );
        }}
      </Q>
      <p className="text-xs text-slate-500">Each bar shows how much one input pushed this week's forecast up (blue) or down (orange) compared with a typical forecast.</p>
    </div>
  );
}

function Quality() {
  const q = useQuery({ queryKey: ["acc-users"], queryFn: () => api(`/dashboards/accuracy-for-users`) });
  return (
    <Q q={q}>
      {(d: any) =>
        !d.weeks.length ? <Empty>{d.message}</Empty> : (
          <div className="grid gap-4 md:grid-cols-2">
            <Chart title="Forecast vs actual, total" unit="units / week" csvRows={d.weeks}
              option={{ xAxis: { type: "category", data: d.weeks.map((w: any) => w.week) }, yAxis: { type: "value" },
                series: [{ name: "actual", type: "line", data: d.weeks.map((w: any) => w.actual_total) }, { name: "forecast", type: "line", data: d.weeks.map((w: any) => w.forecast_total) }] }} />
            <div className="card text-sm">
              <h3 className="mb-2 font-semibold">How far off were we? (by family)</h3>
              <p className="mb-2 text-xs text-slate-500">Avg. error = total absolute miss as % of actual sales. Compared with the simple rule "next week = this week".</p>
              <table className="w-full"><thead><tr><th>Family</th><th className="text-right">Avg. error</th><th>vs. "same as last week"</th></tr></thead>
                <tbody>{d.families.map((f: any) => (
                  <tr key={f.family}><td>{f.family}</td><td className="text-right">{pct(f.error_pct)}</td>
                    <td>{f.better_than_last_week ? <span className="rounded bg-emerald-100 px-1 text-emerald-800 dark:bg-emerald-900 dark:text-emerald-200">better ✓</span> : <span className="rounded bg-orange-100 px-1 text-orange-800 dark:bg-orange-900 dark:text-orange-200">worse</span>}</td></tr>
                ))}</tbody></table>
            </div>
          </div>
        )}
    </Q>
  );
}

function Planning({ runId }: { runId: string }) {
  const q = useQuery({ queryKey: ["run", runId], queryFn: () => api<ForecastRun>(`/forecast/${runId}`) });
  return (
    <Q q={q}>
      {(r) => {
        const by = new Map<number, { store_nbr: number; forecast: number; low: number; high: number }>();
        r.items.forEach((i) => {
          const s = by.get(i.store_nbr) ?? { store_nbr: i.store_nbr, forecast: 0, low: 0, high: 0 };
          s.forecast += i.prediction; s.low += i.lower ?? i.prediction; s.high += i.upper ?? i.prediction;
          by.set(i.store_nbr, s);
        });
        const rows = [...by.values()].sort((a, b) => a.store_nbr - b.store_nbr).map((s) => ({ ...s, forecast: Math.round(s.forecast), low: Math.round(s.low), high: Math.round(s.high) }));
        return (
          <Chart title="Order planning per store (with safety range)" unit="units next week" height={380} csvRows={rows}
            option={{ xAxis: { type: "category", data: rows.map((s) => s.store_nbr), name: "store" }, yAxis: { type: "value" },
              series: [{ name: "forecast", type: "bar", data: rows.map((s) => s.forecast) }, { name: "safe upper range (80%)", type: "line", data: rows.map((s) => s.high), showSymbol: false }] }} />
        );
      }}
    </Q>
  );
}

function ForecastTable({ items, runId, onPick }: { items: ForecastItem[]; runId: string; onPick: (s: any) => void }) {
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<{ col: keyof ForecastItem | "change"; asc: boolean }>({ col: "prediction", asc: false });
  const rows = useMemo(() => {
    const withChange = items.map((i) => ({ ...i, change: i.naive_prediction ? (100 * (i.prediction - i.naive_prediction)) / i.naive_prediction : null }));
    const f = search.toLowerCase();
    const filtered = withChange.filter((i) => !f || i.family.toLowerCase().includes(f) || String(i.store_nbr) === f);
    return filtered.sort((a: any, b: any) => (a[sort.col] > b[sort.col] ? 1 : -1) * (sort.asc ? 1 : -1));
  }, [items, search, sort]);
  const head = (col: typeof sort.col, label: string, right = false) => (
    <th className={`cursor-pointer select-none ${right ? "text-right" : ""}`} aria-sort={sort.col === col ? (sort.asc ? "ascending" : "descending") : "none"}
      onClick={() => setSort({ col, asc: sort.col === col ? !sort.asc : false })}>
      {label}{sort.col === col ? (sort.asc ? " ▲" : " ▼") : ""}
    </th>
  );
  const exportRows = rows.map(({ change, ...r }) => ({ ...r, change_pct: change === null ? null : Math.round(change * 10) / 10 }));
  return (
    <div className="card">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h3 className="font-semibold">All forecasts</h3>
        <input className="input" placeholder="Search family or store #" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search" />
        <span className="text-xs text-slate-500">{rows.length} rows</span>
        <div className="ml-auto flex gap-2">
          <button className="btn-ghost" onClick={() => downloadCsv(`forecast-${runId.slice(0, 8)}`, exportRows)}>Export CSV</button>
          <button className="btn-ghost" onClick={() => downloadXls(`forecast-${runId.slice(0, 8)}`, exportRows)}>Export Excel</button>
        </div>
      </div>
      <div className="max-h-[480px] overflow-auto">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-white dark:bg-slate-800">
            <tr>{head("store_nbr", "Store")}{head("family", "Family")}{head("prediction", "Forecast", true)}{head("naive_prediction", "Last week", true)}{head("change", "Change", true)}<th className="text-right">Likely range (80%)</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.store_nbr}${r.family}`} className="cursor-pointer border-t border-slate-100 hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-700" onClick={() => onPick(r)}>
                <td>{r.store_nbr}</td><td>{r.family}</td><td className="text-right">{fmt(r.prediction)}</td><td className="text-right">{fmt(r.naive_prediction)}</td>
                <td className="text-right">{pct(r.change)}</td><td className="text-right text-slate-500">{r.lower !== null ? `${fmt(r.lower)} – ${fmt(r.upper)}` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && <Empty>No rows match.</Empty>}
      </div>
    </div>
  );
}
