export const fmt = (v: number | null | undefined, digits = 0) =>
  v === null || v === undefined || Number.isNaN(v) ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: digits });

export const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);

/** Download rows as CSV. */
export function downloadCsv(name: string, rows: Record<string, unknown>[]) {
  if (!rows.length) return;
  const cols = Object.keys(rows[0]);
  const esc = (v: unknown) => {
    const s = v === null || v === undefined ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const text = [cols.join(","), ...rows.map((r) => cols.map((c) => esc(r[c])).join(","))].join("\n");
  saveBlob(new Blob([text], { type: "text/csv" }), name.endsWith(".csv") ? name : name + ".csv");
}

/** Excel-readable export without a dependency: SpreadsheetML 2003 (.xls). */
export function downloadXls(name: string, rows: Record<string, unknown>[]) {
  if (!rows.length) return;
  const cols = Object.keys(rows[0]);
  const x = (s: unknown) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;");
  const cell = (v: unknown) =>
    typeof v === "number" ? `<Cell><Data ss:Type="Number">${v}</Data></Cell>` : `<Cell><Data ss:Type="String">${x(v)}</Data></Cell>`;
  const xml = `<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet ss:Name="forecast"><Table><Row>${cols
    .map(cell)
    .join("")}</Row>${rows.map((r) => `<Row>${cols.map((c) => cell(r[c])).join("")}</Row>`).join("")}</Table></Worksheet></Workbook>`;
  saveBlob(new Blob([xml], { type: "application/vnd.ms-excel" }), name + ".xls");
}

function saveBlob(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

// Blue, orange, teal, ochre, magenta: validated for CVD separation and 3:1 contrast on white.
export const PALETTE = ["#2A55E5", "#F26B1D", "#0E9F8E", "#8A6D00", "#C42A7A"];
// Status and diverging colours for marks (never series colours): good / bad, and above / below zero.
export const GOOD = "#0B7A3B";
export const BAD = "#C8102E";
export const UP = "#2A55E5";
export const QUIET = "#A3A3AD";  // marks that are fine, next to BAD ones
