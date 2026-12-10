import { useEffect, useRef } from "react";
import * as echarts from "echarts";
import { PALETTE, downloadCsv } from "../util";

/**
 * ECharts wrapper used by every chart: title, units, tooltip, legend,
 * PNG download (toolbox) and CSV download (button, from `csvRows`).
 */
export function Chart({
  title,
  unit,
  option,
  csvRows,
  height = 320,
  onClick,
}: {
  title: string;
  unit?: string;
  option: echarts.EChartsOption;
  csvRows?: Record<string, unknown>[];
  height?: number;
  onClick?: (p: any) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current) return;
    const dark = document.documentElement.classList.contains("dark");
    const chart = echarts.init(ref.current, dark ? "dark" : undefined);
    chart.setOption({
      color: PALETTE,
      backgroundColor: "transparent",
      tooltip: { trigger: "axis" },
      legend: { top: 0 },
      grid: { left: 60, right: 20, top: 40, bottom: 40 },
      toolbox: { right: 0, feature: { saveAsImage: { title: "PNG", name: title } } },
      ...option,
    });
    if (onClick) chart.on("click", onClick);
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(ref.current);
    return () => {
      ro.disconnect();
      chart.dispose();
    };
  }, [option, title, onClick]);

  return (
    <figure className="card">
      <figcaption className="mb-2 flex items-center justify-between">
        <span className="font-semibold">
          {title}
          {unit && <span className="ml-1 text-xs font-normal text-slate-500">({unit})</span>}
        </span>
        {csvRows && csvRows.length > 0 && (
          <button className="btn-ghost text-xs" onClick={() => downloadCsv(title, csvRows)} aria-label={`Download ${title} as CSV`}>
            CSV
          </button>
        )}
      </figcaption>
      <div ref={ref} style={{ height }} role="img" aria-label={title} />
    </figure>
  );
}
