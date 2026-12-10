import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, post, type ForecastRun, type Store } from "../api";
import { ErrorBox, Q, toast } from "../components/ui";

type Scope = "all" | "stores" | "families" | "single";

/** Forecast wizard: scope -> origin week -> data checks -> run. */
export default function Wizard() {
  const nav = useNavigate();
  const [step, setStep] = useState(1);
  const [scope, setScope] = useState<Scope>("all");
  const [stores, setStores] = useState<number[]>([]);
  const [fams, setFams] = useState<string[]>([]);
  const [origin, setOrigin] = useState("");

  const storeQ = useQuery({ queryKey: ["stores"], queryFn: () => api<Store[]>("/stores") });
  const famQ = useQuery({ queryKey: ["families"], queryFn: () => api<string[]>("/families") });
  const weeksQ = useQuery({ queryKey: ["weeks"], queryFn: () => api<{ latest_week: string; latest_complete_week: string }>("/weeks/latest") });
  const seriesQ = useQuery({ queryKey: ["series"], queryFn: () => api<{ store_nbr: number; family: string }[]>("/series"), enabled: step >= 3 });

  const originWeek = origin || weeksQ.data?.latest_complete_week || "";
  const series = (): { store_nbr: number; family: string }[] | null => {
    if (scope === "all") return null;
    const all = seriesQ.data ?? [];
    if (scope === "stores") return all.filter((s) => stores.includes(s.store_nbr));
    if (scope === "families") return all.filter((s) => fams.includes(s.family));
    return stores[0] && fams[0] ? [{ store_nbr: stores[0], family: fams[0] }] : [];
  };

  const run = useMutation({
    mutationFn: () => post<ForecastRun>("/forecast", { origin_week: originWeek || undefined, series: series(), horizon_weeks: 1 }),
    onSuccess: (r) => {
      toast(r.reused ? `Same forecast already existed: run ${r.run_id.slice(0, 8)}` : `Forecast ready: run ${r.run_id.slice(0, 8)}`);
      nav(`/results/${r.run_id}`);
    },
    onError: (e: any) => toast(e.message, "error"),
  });

  const steps = ["Scope", "Origin week", "Data checks", "Run"];
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <h1>New forecast</h1>
      <ol className="flex gap-4 text-sm" aria-label="Steps">
        {steps.map((s, i) => (
          <li key={s} aria-current={step === i + 1 ? "step" : undefined}
            className={`flex-1 border-t-2 pt-2 ${step === i + 1 ? "border-accent font-semibold text-ink" : step > i + 1 ? "border-ink text-ink" : "border-rule text-muted"}`}>
            <span className="numeral mr-2 text-2xl">{String(i + 1).padStart(2, "0")}</span>{s}
          </li>
        ))}
      </ol>

      {step === 1 && (
        <div className="card space-y-3">
          <fieldset className="space-y-1">
            <legend className="font-medium">What should be forecast?</legend>
            {([["all", "All stores and product families"], ["stores", "Selected stores"], ["families", "Selected product families"], ["single", "One store + one family"]] as [Scope, string][]).map(([v, l]) => (
              <label key={v} className="flex items-center gap-2">
                <input type="radio" name="scope" checked={scope === v} onChange={() => setScope(v)} /> {l}
              </label>
            ))}
          </fieldset>
          {(scope === "stores" || scope === "single") && (
            <Q q={storeQ}>
              {(st) => (
                <label className="block text-sm">
                  Store{scope === "stores" ? "s (Ctrl/Cmd for several)" : ""}
                  <select multiple={scope === "stores"} className="input mt-1 block w-full" size={scope === "stores" ? 8 : 1}
                    value={scope === "stores" ? stores.map(String) : String(stores[0] ?? "")}
                    onChange={(e) => setStores(Array.from(e.target.selectedOptions).map((o) => Number(o.value)).filter(Boolean))}>
                    {scope === "single" && <option value="">choose…</option>}
                    {st.map((s) => <option key={s.store_nbr} value={s.store_nbr}>#{s.store_nbr} {s.city} (type {s.type})</option>)}
                  </select>
                </label>
              )}
            </Q>
          )}
          {(scope === "families" || scope === "single") && (
            <Q q={famQ}>
              {(fs) => (
                <label className="block text-sm">
                  Product famil{scope === "families" ? "ies (Ctrl/Cmd for several)" : "y"}
                  <select multiple={scope === "families"} className="input mt-1 block w-full" size={scope === "families" ? 8 : 1}
                    value={scope === "families" ? fams : fams[0] ?? ""}
                    onChange={(e) => setFams(Array.from(e.target.selectedOptions).map((o) => o.value).filter(Boolean))}>
                    {scope === "single" && <option value="">choose…</option>}
                    {fs.map((f) => <option key={f}>{f}</option>)}
                  </select>
                </label>
              )}
            </Q>
          )}
          <button className="btn" onClick={() => setStep(2)}
            disabled={(scope === "stores" && !stores.length) || (scope === "families" && !fams.length) || (scope === "single" && (!stores[0] || !fams[0]))}>
            Next
          </button>
        </div>
      )}

      {step === 2 && (
        <div className="card space-y-3">
          <Q q={weeksQ}>
            {(w) => (
              <>
                <p className="text-sm">Weeks end on Sunday. We forecast the week <b>after</b> the week you choose.</p>
                <label className="block text-sm">
                  Last week with known sales
                  <input type="date" className="input ml-2" value={originWeek} step={7} max={w.latest_complete_week}
                    onChange={(e) => setOrigin(e.target.value)} />
                </label>
                <p className="text-xs muted">Default: latest complete week ({w.latest_complete_week}).</p>
              </>
            )}
          </Q>
          <div className="flex gap-2">
            <button className="btn-ghost" onClick={() => setStep(1)}>Back</button>
            <button className="btn" onClick={() => setStep(3)} disabled={!originWeek || new Date(originWeek).getUTCDay() !== 0}>Next</button>
          </div>
          {originWeek && new Date(originWeek).getUTCDay() !== 0 && <p className="text-sm text-bad">Please pick a Sunday.</p>}
        </div>
      )}

      {step === 3 && (
        <div className="card space-y-2 text-sm">
          <h2 className="text-xl">Data checks</h2>
          <Check ok={!!weeksQ.data && originWeek <= weeksQ.data.latest_complete_week} label={`Sales for the week ending ${originWeek} are complete`} />
          <Check ok={!!seriesQ.data?.length} label={`${seriesQ.data?.length ?? "…"} store/family series available`} />
          <Check ok={scope === "all" || (series()?.length ?? 0) > 0} label={`${scope === "all" ? "all" : series()?.length ?? 0} series selected`} />
          <p className="text-xs muted">Holidays are known in advance; the forecast uses the holiday calendar of the target week.</p>
          <div className="flex gap-2">
            <button className="btn-ghost" onClick={() => setStep(2)}>Back</button>
            <button className="btn" onClick={() => setStep(4)}>Next</button>
          </div>
        </div>
      )}

      {step === 4 && (
        <div className="card space-y-3">
          <p className="text-sm">Ready to forecast <b>{scope === "all" ? "all series" : `${series()?.length} series`}</b> for the week after <b>{originWeek}</b>.</p>
          <div className="flex gap-2">
            <button className="btn-ghost" onClick={() => setStep(3)} disabled={run.isPending}>Back</button>
            <button className="btn" onClick={() => run.mutate()} disabled={run.isPending}>{run.isPending ? "Running…" : "Run forecast"}</button>
          </div>
          {run.isPending && <div className="breathe h-1.5 w-full rounded-full bg-accent" role="progressbar" aria-label="running" />}
          {run.isError && <ErrorBox error={run.error} />}
        </div>
      )}
    </div>
  );
}

function Check({ ok, label }: { ok: boolean; label: string }) {
  return <div className="flex items-center gap-2"><span className={`${ok ? "badge-good" : "badge-bad"} w-14 justify-center`}>{ok ? "OK" : "Check"}</span> {label}</div>;
}
