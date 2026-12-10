import { useEffect, useRef } from "react";
import * as echarts from "echarts";
import { PALETTE, downloadCsv } from "../util";

// One theme for every chart: validated palette, black ink, recessive hairline grid, the page's sans.
const INK = "#111111", MUTED = "#5b5b66", RULE = "#e3e3e8";
const axis = { axisLine: { lineStyle: { color: RULE } }, axisTick: { show: false }, axisLabel: { color: MUTED }, splitLine: { lineStyle: { color: RULE } } };
echarts.registerTheme("swiss", {
  color: PALETTE,
  backgroundColor: "transparent",
  textStyle: { fontFamily: '"Helvetica Neue", Helvetica, Arial, sans-serif', color: INK },
  legend: { textStyle: { color: INK } },
  tooltip: { backgroundColor: "#ffffff", borderColor: INK, borderWidth: 1, textStyle: { color: INK } },
  categoryAxis: axis, valueAxis: axis, timeAxis: axis, logAxis: axis,
  bar: { itemStyle: { borderRadius: [4, 4, 0, 0] }, barMaxWidth: 48 },
  line: { lineStyle: { width: 2 }, symbolSize: 8 },
});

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
    const chart = echarts.init(ref.current, "swiss");
    chart.setOption({
      tooltip: { trigger: "axis" },
      legend: { top: 0, show: Array.isArray(option.series) && option.series.length > 1 },  // one series: the title names it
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
      <figcaption className="mb-3 flex items-start justify-between gap-4">
        <span>
          <span className="block font-bold tracking-tight">{title}</span>
          {unit && <span className="muted block text-xs">{unit}</span>}
        </span>
        {csvRows && csvRows.length > 0 && (
          <button className="btn-ghost px-2 py-1 text-xs" onClick={() => downloadCsv(title, csvRows)} aria-label={`Download ${title} as CSV`}>
            CSV
          </button>
        )}
      </figcaption>
      <div ref={ref} style={{ height }} role="img" aria-label={title} />
    </figure>
  );
}
