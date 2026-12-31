/** Typed API layer. All GETs carry the app-wide `as_of` (replay mode); auth is a bearer token from localStorage. */

import { readPreference } from "./preferences";
import { apiUrl } from "./workspace";

export type Tier = "critical" | "high" | "medium" | "low";
export type Badge = "NEW" | "RISING" | "CAVEATED" | "CONTESTED" | "UPDATE" | "CORRECTION" | "RETRACTION";
export type Audience = string;

export interface ExposurePathT {
  ticker?: string; instrument_id?: string; fund_id?: string | null; snapshot_id?: string | null; direction?: string; held?: boolean; holding_status?: "held" | "not_held" | "not_disclosed" | "not_reconciled"; fund_weight?: number | null; path?: string | string[];
  note?: string; theses?: string[];
}
export interface ThesisImpact { thesis?: string; pillar?: string; impact?: string; why?: string }
export interface Forecast {
  ticker?: string; direction?: string; horizon_days?: number; basis?: string; lean?: string; p?: number;
  probability_event?: string | null;
  reliability?: { calibrated?: boolean; status?: string; reason?: string; settled?: number; needed?: number; hit_rate?: number };
  withheld?: string;
}
export interface Card {
  priority_origin?: "model" | "legacy";
  fund_relevance?: import("./components/investments/relevanceTypes").RelevanceSummary;
  id: string; sample?: boolean; type?: string; tier?: Tier | string; claim?: string; status?: string; badges?: (Badge | string)[];
  entities?: string[]; exposure?: ExposurePathT[]; theses?: ThesisImpact[];
  take?: Record<string, unknown> & {
    adopt?: string; how_to_try?: string; effort?: string; licence?: string; license?: string; cost?: string;
    benchmarks?: unknown; questions?: string[]; suggested_step?: string; step?: string; summary?: string;
  };
  verdict?: string | null; forecast?: Forecast | null;
  why?: { row?: string; rationale?: string; route?: unknown } | null;
  sources?: number | null; lead_days?: number | null; revision?: number; change_kind?: string;
  available_at?: string | null; debate?: { lean?: string; shadow?: boolean } | null;
}
export interface FunnelStep { step: string; total?: number; done?: number; dropped?: number; abstained?: number; cost_usd?: number }
export interface BannerT { kind: string; text: string; source?: string }
export interface SourceUpdate {
  id: string; title: string; url?: string | null; source: string;
  published_at?: string | null; collected_at: string;
}
export interface Feed {
  empty_reason?: string | null; setup_state?: string | null; sample_only?: boolean;
  fund_context?: { id: string; name: string; snapshot_id: string | null; coverage: { holdings_scope: string; freshness_status: string; sample_inputs: boolean } | null } | null;
  source_updates?: SourceUpdate[];
  audience?: string; as_of?: string; funnel?: FunnelStep[]; banners?: BannerT[]; insights?: Card[];
  nothing_material?: { reviewed?: number; filtered?: number; since?: string } | null;
  earlier_priority?: { critical: number; high: number; oldest_at: string; since: string } | null;
  note?: { id: string; title?: string; status?: string; top_call?: unknown; at?: string } | null;
}
export interface FollowUpT { id: string; kind?: string; text?: string; status?: string; due_at?: string | null }
export interface Evidence {
  source_missing?: boolean;
  source_unavailable?: boolean;
  coverage_gaps?: { reason: string }[];
  id: string; kind?: string; value?: unknown; unit?: string | null; url?: string | null; published_at?: string | null;
  available_at?: string | null; producer?: string | null; inputs?: string[];
  source?: { title?: string; url?: string; kind?: string; connector?: string; published_at?: string; available_at?: string } | null;
  context?: { before?: string; match?: string; after?: string } | null;
  lineage?: LineageNode | { tree?: LineageNode } | null;
}
export interface LineageNode {
  id?: string; kind?: string; producer?: string; missing?: boolean; unavailable?: boolean; truncated?: boolean; inputs?: LineageNode[];
  item?: { item_id?: string; url?: string; title?: string }; raw?: { raw_id?: string; content_hash?: string; fetched_at?: string };
}
export interface Debate {
  visibility?: "private" | "workspace";
  id?: string; bull?: { opening?: string; rebuttal?: string; args?: unknown[] } | string | null;
  bear?: { opening?: string; rebuttal?: string; args?: unknown[] } | string | null;
  rebuttals?: unknown; struck?: (string | { text?: string; reason?: string; side?: string })[] | number;
  judge?: { lean?: string; p?: number; width?: number; cruxes?: unknown[]; falsifiers?: unknown[]; model?: string; contested?: boolean; rounds?: number } | null;
  risk_veto?: { requested?: string; applied?: string } | null; shadow?: boolean; cost_usd?: number; trigger?: string;
  run_id?: string;
}

export interface ApiFailure {
  code?: string;
  message?: string;
  retryable?: boolean;
  current_revision?: number | string;
  field_errors?: { field: string; message: string; code: string }[];
  detail?: unknown;
}

export class ApiError extends Error {
  constructor(public status: number, public body: unknown, message: string) { super(message); }
  get code(): string | undefined { return (this.body as ApiFailure | null)?.code; }
  get retryable(): boolean { return (this.body as ApiFailure | null)?.retryable === true; }
  get currentRevision(): number | string | undefined { return (this.body as ApiFailure | null)?.current_revision; }
}

let asOf: string | null = null;
export function setApiAsOf(v: string | null) { asOf = v; }
export function getApiAsOf() { return asOf; }

export function token(): string {
  try { const stored = readPreference("token", "demo"); return (stored.startsWith("session") || stored === "signed-out") ? "" : stored; } catch { return "demo"; }
}

export function withAsOf(path: string): string {
  if (!asOf || !path.startsWith("/intel/") || /[?&]as_of=/.test(path)) return path;
  return path + (path.includes("?") ? "&" : "?") + "as_of=" + encodeURIComponent(asOf);
}

async function parse(r: Response): Promise<unknown> {
  const text = await r.text();
  if (!text) return null;
  try { return JSON.parse(text); } catch { return text; }
}

export function friendly(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 422) {
      const detail = (e.body as { detail?: unknown } | null)?.detail;
      if (Array.isArray(detail)) {
        const messages = detail.filter((d) => d && typeof d.msg === "string").slice(0, 4).map((d) => {
          const path = Array.isArray(d.loc) ? d.loc.filter((v: unknown) => typeof v === "string" || typeof v === "number").filter((v: string | number, i: number) => i !== 0 || !["body", "query", "path"].includes(String(v))).join(".") : "";
          return `${path ? path + ": " : ""}${d.msg.replace(/^Value error, /, "")}`;
        });
        if (messages.length) return messages.join("\n");
      }
    }
    if (e.status === 403) {
      if (/csrf/i.test(e.message)) return "Your sign-in session could not be verified. Reload the page and sign in again.";
      return /read.only/i.test(e.message) ? "Read-only access: this account cannot make changes." : "Your account does not have permission to perform this action.";
    }
    if (e.status === 401) return "Your session is unavailable or has expired. Sign in again.";
    if (e.status === 404) return "Not found (or not yet available as of the replay date).";
    if (e.status === 501) return "Not available yet on this server.";
    return e.message;
  }
  return String(e instanceof Error ? e.message : e);
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  if (method !== "GET" && asOf && path.startsWith("/intel/")) {
    const detail = "Replay mode is read-only. Return to live before making changes.";
    throw new ApiError(409, { detail }, detail);
  }
  const headers: Record<string, string> = token() ? { Authorization: `Bearer ${token()}` } : {};
  const csrf = document.cookie.split("; ").find((v) => v.startsWith("fi_csrf="))?.split("=")[1];
  if (csrf && method !== "GET") headers["X-CSRF-Token"] = decodeURIComponent(csrf);
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const url = apiUrl(method === "GET" ? withAsOf(path) : path);
  const r = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await parse(r);
  if (!r.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    const failure = data as ApiFailure | null;
    const msg = typeof detail === "string" ? detail : typeof failure?.message === "string" ? failure.message : `${r.status} ${r.statusText}`;
    throw new ApiError(r.status, data, msg);
  }
  return data as T;
}

export const api = {
  put: <T = any>(path: string, body?: unknown) => request<T>("PUT", path, body),
  delete: <T = any>(path: string) => request<T>("DELETE", path),
  get: <T = any>(path: string) => request<T>("GET", path), // eslint-disable-line @typescript-eslint/no-explicit-any
  post: <T = any>(path: string, body: unknown = {}) => request<T>("POST", path, body), // eslint-disable-line @typescript-eslint/no-explicit-any
  patch: <T = any>(path: string, body: unknown = {}) => request<T>("PATCH", path, body), // eslint-disable-line @typescript-eslint/no-explicit-any
  text: async (path: string): Promise<string> => {
    const r = await fetch(apiUrl(withAsOf(path)), { headers: { Authorization: `Bearer ${token()}` } });
    if (!r.ok) throw new ApiError(r.status, null, `${r.status} ${r.statusText}`);
    return r.text();
  },
  blob: async (path: string): Promise<Blob> => {
    const r = await fetch(apiUrl(withAsOf(path)), { headers: { Authorization: `Bearer ${token()}` } });
    if (!r.ok) {
      const body = await parse(r);
      const detail = (body as { detail?: unknown } | null)?.detail;
      throw new ApiError(r.status, body, typeof detail === "string" ? detail : `${r.status} ${r.statusText}`);
    }
    return r.blob();
  },
};

/** Server-sent events over fetch (EventSource cannot send the Authorization header). */
export async function streamEvents(path: string, onEvent: (event: string, data: unknown) => void,
  signal: AbortSignal): Promise<void> {
  const r = await fetch(apiUrl(path), { headers: { Authorization: `Bearer ${token()}`, Accept: "text/event-stream" }, signal });
  if (!r.ok || !r.body) throw new ApiError(r.status, null, `${r.status} ${r.statusText}`);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.search(/\r?\n\r?\n/)) >= 0) {
      const chunk = buf.slice(0, i);
      buf = buf.slice(i).replace(/^\r?\n\r?\n/, "");
      let event = "message";
      const data: string[] = [];
      for (const line of chunk.split(/\r?\n/)) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (!data.length) continue;
      const raw = data.join("\n");
      let parsed: unknown = raw;
      try { parsed = JSON.parse(raw); } catch { /* keep text */ }
      onEvent(event, parsed);
    }
  }
}
