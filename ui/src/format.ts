/** Small, defensive formatters. Every input may be null/undefined/garbage. */

export function toDate(v: unknown): Date | null {
  if (!v) return null;
  const d = new Date(String(v));
  return isNaN(d.getTime()) ? null : d;
}

export function ago(v: unknown, now: Date = new Date()): string {
  const d = toDate(v);
  if (!d) return "–";
  const s = Math.round((now.getTime() - d.getTime()) / 1000);
  const abs = Math.abs(s);
  const fut = s < 0;
  const f = (n: number, u: string) => (fut ? `in ${n}${u}` : `${n}${u} ago`);
  if (abs < 60) return fut ? "soon" : "just now";
  if (abs < 3600) return f(Math.round(abs / 60), "m");
  if (abs < 86400) return f(Math.round(abs / 3600), "h");
  return f(Math.round(abs / 86400), "d");
}

const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function day(v: unknown): string {
  const d = toDate(v);
  return d ? `${d.getDate()} ${MON[d.getMonth()]} ${d.getFullYear()}` : "–";
}
export function dt(v: unknown): string {
  const d = toDate(v);
  if (!d) return "–";
  return `${d.getDate()} ${MON[d.getMonth()]} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

export function num(v: unknown, digits = 0): string {
  const n = typeof v === "number" ? v : Number(v);
  if (v === null || v === undefined || v === "" || isNaN(n)) return "–";
  return n.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits });
}
export function usd(v: unknown, digits = 2): string {
  const s = num(v, digits);
  return s === "–" ? s : `$${s}`;
}
/** Fractions (0..1) become percentages; values already >1 are treated as percentages. */
export function pct(v: unknown, digits = 0): string {
  const n = typeof v === "number" ? v : Number(v);
  if (v === null || v === undefined || v === "" || isNaN(n)) return "–";
  return `${num(Math.abs(n) <= 1 ? n * 100 : n, digits)}%`;
}

export type Dir = "up" | "down" | "flat";
export function dirOf(v: unknown): Dir {
  const s = String(v ?? "").toLowerCase();
  if (["+", "up", "positive", "long", "bull", "strengthen", "strengthens", "strengthened", "supports", "support", "▲"].includes(s)) return "up";
  if (["-", "−", "down", "negative", "short", "bear", "weaken", "weakens", "weakened", "contradicts", "contradict", "▼"].includes(s)) return "down";
  return "flat";
}
export const ARROW: Record<Dir, string> = { up: "▲", down: "▼", flat: "–" };
export const DIR_LABEL: Record<Dir, string> = { up: "up", down: "down", flat: "neutral" };

export function str(v: unknown): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "string") return v;
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  try { return JSON.stringify(v); } catch { return String(v); }
}

export function arr<T = unknown>(v: unknown): T[] {
  return Array.isArray(v) ? (v as T[]) : [];
}

export function obj(v: unknown): Record<string, unknown> {
  return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
}

export function shortId(id: unknown): string {
  const s = str(id);
  return s.includes(":") ? s.split(":").slice(1).join(":") : s;
}
