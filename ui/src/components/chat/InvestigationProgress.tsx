import { useState } from "react";
import { Link } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { useApi, useInterval } from "../../hooks";
import { dt } from "../../format";

export interface Investigation { id: string; execution_type: string; title: string; requested_outcome: string; status: string; investigation_status: string; summary?: string | null; created_at?: string; conversation_url?: string | null; result_url?: string | null; cancel_path?: string | null; details: Record<string, unknown> }
const active = ["queued", "running", "retrying", "cancel_requested"];
export function InvestigationCard({ item, onChange }: { item: Investigation; onChange: () => void }) {
  const { readOnly, asOf, toast } = useApp();
  const [pending, setPending] = useState(false);
  const status = item.investigation_status.replaceAll("_", " ");
  async function cancel() {
    if (pending || !item.cancel_path || readOnly || asOf) return;
    setPending(true);
    try { await api.post(item.cancel_path, {}); toast("Cancellation requested; status will update when the worker stops.", "info"); onChange(); }
    catch (error) { toast(friendly(error), "error"); }
    finally { setPending(false); }
  }
  return <article className="card stack" aria-label={`Investigation: ${item.title}`}><div className="row between"><h3>{item.title}</h3><span className={`badge ${active.includes(item.status) ? "warn" : ""}`}>{status}</span></div><p className="small">{item.requested_outcome}</p>{item.summary && <p className="small">{item.summary}</p>}{item.status === "cancel_requested" && <p role="status">Cancellation requested. Waiting for the worker to stop; completed effects are retained.</p>}<div className="row">{item.result_url && <Link to={item.result_url}>{item.investigation_status === "awaiting_input" ? "Continue with requested input" : active.includes(item.status) ? "Open investigation" : "Open result"}</Link>}{item.conversation_url && item.conversation_url !== item.result_url && <Link to={item.conversation_url}>Return to conversation</Link>}{item.cancel_path && <button className="danger" disabled={pending || readOnly || Boolean(asOf) || item.status === "cancel_requested"} onClick={cancel}>{pending ? "Requesting…" : item.status === "cancel_requested" ? "Cancellation requested" : "Cancel investigation"}</button>}</div><details><summary>Execution details</summary><dl className="kv"><dt>Execution type</dt><dd>{item.execution_type.replaceAll("_", " ")}</dd><dt>Identifier</dt><dd className="mono">{item.id}</dd><dt>Execution status</dt><dd>{item.status}</dd><dt>Created</dt><dd>{dt(item.created_at)}</dd></dl><pre className="small whitespace-pre-wrap">{JSON.stringify(item.details, null, 2)}</pre></details></article>;
}
export function InvestigationProgress({ conversationId }: { conversationId: string }) {
  const { asOf } = useApp();
  const { data, error, reload } = useApi<{ items: Investigation[] }>(`/intel/investigation-progress?thread_id=${encodeURIComponent(conversationId)}&limit=10`);
  useInterval(reload, asOf ? null : 5_000);
  if (error) return <p role="status">Investigation progress unavailable. <Link to={`/intel/tasks?thread_id=${encodeURIComponent(conversationId)}`}>Open Research tasks</Link></p>;
  if (!data?.items.length) return null;
  return <details className="panel" open={data.items.some(item => active.includes(item.status) || item.investigation_status === "awaiting_input")}><summary>Investigation progress · {data.items.length}{data.items.length === 10 ? "+" : ""} {data.items.length === 1 ? "execution" : "executions"}</summary><div className="stack">{data.items.slice(0, 3).map(item => <InvestigationCard key={`${item.execution_type}:${item.id}`} item={item} onChange={reload} />)}<Link to={`/intel/tasks?thread_id=${encodeURIComponent(conversationId)}`}>View linked work and history →</Link></div></details>;
}
