// Small fetch wrapper: adds the X-API-Key header and turns {error: {...}} into exceptions.
export const API = "/api/v1";

export function getKey(): string {
  return localStorage.getItem("apiKey") ?? "";
}
export function setKey(k: string) {
  localStorage.setItem("apiKey", k);
}

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: unknown) {
    super(message);
  }
}

export async function api<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(API + path, {
    ...init,
    headers: { "Content-Type": "application/json", "X-API-Key": getKey(), ...(init.headers ?? {}) },
  });
  const isJson = res.headers.get("content-type")?.includes("json");
  const body = isJson ? await res.json() : await res.text();
  if (!res.ok) {
    const e = (body as any)?.error ?? {};
    throw new ApiError(res.status, e.code ?? "http_error", e.message ?? res.statusText, e.details);
  }
  return body as T;
}

export const post = <T = any>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const put = <T = any>(path: string, body: unknown) => api<T>(path, { method: "PUT", body: JSON.stringify(body) });

export function qs(params: Record<string, unknown>): string {
  const p = Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "");
  return p.length ? "?" + new URLSearchParams(p.map(([k, v]) => [k, String(v)])).toString() : "";
}

// ------------------------------------------------------------------ types (subset of the OpenAPI schema)
export interface ForecastItem {
  store_nbr: number;
  family: string;
  target_week: string;
  prediction: number;
  naive_prediction: number | null;
  lower: number | null;
  upper: number | null;
}
export interface ForecastRun {
  run_id: string;
  created_at: string;
  model_version: string;
  origin_week: string;
  target_week: string;
  n_series: number;
  latency_ms: number;
  status: string;
  requested_by: string | null;
  reused?: boolean;
  skipped?: { store_nbr: number; family: string; reason: string }[];
  items: ForecastItem[];
}
export interface Store {
  store_nbr: number;
  city: string;
  state: string;
  type: string;
  cluster: number;
}
