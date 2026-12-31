import { Link } from "react-router";
import { useApi, useInterval, useQueryParam } from "../../hooks";
import { useApp } from "../../context";
import { dt } from "../../format";

interface MonitorSummary { id: string; type: string; title: string; definition: unknown; lifecycle: string; result: unknown; privacy: string; last_check?: string; next_check?: string; cadence_due_at?: string; timing_note: string; due_at?: string; url: string; evidence?: unknown }
const names: Record<string, string> = { finding_match: "Finding match", structured_condition: "Structured condition", follow_up: "Follow-up" };
function resultText(value: unknown): string {
  if (typeof value === "string") return value.replaceAll("_", " ");
  if (value && typeof value === "object") { const result = value as Record<string, unknown>; return String(result.status ?? result.outcome ?? result.state ?? "Recorded evaluation").replaceAll("_", " "); }
  return "Unknown";
}
export function MonitoringSummary() {
  const { asOf } = useApp();
  const { data, error, reload } = useApi<{ items: MonitorSummary[]; bounded: boolean; history_unavailable: number }>("/intel/monitoring-summary");
  useInterval(reload, asOf ? null : 30_000);
  const [type, setType] = useQueryParam("monitor_type");
  const items = data?.items.filter(item => !type || item.type === type) ?? [];
  return <div className="stack"><div className="filters" role="group" aria-label="Monitoring types">{[["", "All types"], ...Object.entries(names)].map(([key, label]) => <button key={key} aria-pressed={type === key} onClick={() => setType(key)}>{label}</button>)}</div><p className="small muted">Finding matches flag collected findings for review. Structured conditions evaluate explicit inputs. Follow-ups retain their original purpose and history. Missing data remains unknown.</p>{error ? <div role="alert">{error}<button onClick={reload}>Retry monitoring summary</button></div> : !data ? <p role="status">Loading monitoring…</p> : !items.length ? <div className="empty">No permitted monitoring items match this type. Create a monitor or follow-up to get started.</div> : items.map(item => <article className="card stack" key={`${item.type}:${item.id}`}><div className="row between"><span className="badge">{names[item.type]}</span><span className="small muted">{item.privacy === "private" ? "Private" : "Workspace"}</span></div><h3>{item.title}</h3><div className="row"><span>Lifecycle: {item.lifecycle.replaceAll("_", " ")}</span><span>Latest result: {resultText(item.result)}</span></div><p className="small muted">Last check: {item.last_check ? dt(item.last_check) : "Not recorded"} · Next expected check: {item.next_check ? dt(item.next_check) : "Unknown"}{item.due_at ? ` · Follow-up due ${dt(item.due_at)}` : ""}</p><details><summary>What is checked and timing</summary><p>{item.type === "finding_match" ? "Matches newly published findings using the stored subjects and keywords." : item.type === "structured_condition" ? "Evaluates the stored structured condition against its permitted inputs." : "Retained follow-up; inspect its original definition and recorded result."}</p><pre className="small whitespace-pre-wrap">{typeof item.definition === "string" ? item.definition : JSON.stringify(item.definition, null, 2)}</pre><p className="small muted">{item.timing_note}</p>{item.cadence_due_at && <p className="small muted">Cadence target: {dt(item.cadence_due_at)}. This does not establish worker availability.</p>}</details><Link to={item.url}>Open definition, evidence and history →</Link></article>)}{Boolean(data?.history_unavailable) && <p className="small muted">Some historical definitions are unavailable in this view; older values are not invented.</p>}{data?.bounded && <p className="small muted">This summary is bounded. Use Finding matches or Structured conditions to browse their full retained histories.</p>}</div>;
}
