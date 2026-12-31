import { InvestigationCard, type Investigation } from "../../components/chat/InvestigationProgress";
import { RunLink } from "../../components/RunLink";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { api } from "../../api";
import { statusClass } from "../../components/intel/RunTrace";
import { Empty, Kv, Loading, PageHead, Section } from "../../components/ui";
import { useApp } from "../../context";
import { arr, dt, obj, str, usd } from "../../format";
import { useAction, useApi, useInterval } from "../../hooks";
import { Markdown } from "../../components/intel/Markdown";
import { RunStatus } from "./Runs";

interface TaskT { id: string; kind?: string; target?: string; status?: string; summary?: string; created_at?: string; finished_at?: string; cost_usd?: number; run_id?: string; workflow_run_id?: string; thread_id?: string }

function TaskOutput({ id, onFinished, onCancel, cancelling, refresh }: { id: string; onFinished: () => void; onCancel: (id: string) => Promise<void>; cancelling: boolean; refresh: number }) {
  const { data, error, errorStatus, reload } = useApi<unknown>(`/system/tasks/${encodeURIComponent(id)}`);
  const { readOnly } = useApp();
  const active = ["queued", "running", "cancel_requested"].includes(str(obj(data).status));
  const recovering = useRef(false);
  if (data != null) recovering.current = active;
  if (errorStatus && [400, 401, 403, 404, 422].includes(errorStatus)) recovering.current = false;
  useInterval(reload, recovering.current ? 2_000 : null);
  useEffect(() => { if (refresh) reload(); }, [refresh, reload]);
  const status = str(obj(data).status);
  useEffect(() => {
    if (status && !["queued", "running", "cancel_requested"].includes(status)) {
      onFinished(); window.dispatchEvent(new Event("fi:notifications"));
    }
  }, [status, onFinished]);
  if (data == null) return <><Loading error={error} />{error && <button onClick={reload}>Retry loading task</button>}</>;
  const o = obj(data), result = obj(o.result), outputs = obj(result.output);
  let fileResult: unknown = o.output;
  if (typeof fileResult === "string") { try { fileResult = JSON.parse(fileResult); } catch { /* plain text output */ } }
  const file = obj(fileResult);
  const answer = result.answer ?? o.answer ?? obj(file.result).answer;
  const text = answer != null ? str(answer) : !o.result && typeof fileResult === "string" ? fileResult : "";
  const products = Object.values(outputs).map(obj).filter((v) => typeof v.product_id === "string");
  const runId = str(o.workflow_run_id ?? (o.kind === "workflow" ? result.id : null));
  return (
    <div className="stack">
      <details><summary>Execution metadata</summary><Kv entries={[["Status", str(o.status)], ["Created", dt(str(o.created_at))],
        ["Finished", dt(str(o.ended_at))], ["Cost", usd(Number(o.cost_usd ?? 0), 4)]]} /></details>
      {o.summary ? <p>{str(o.summary)}</p> : null}
      {o.error ? <div className="error-box" role="alert">{str(o.error)}</div> : null}
      {["queued", "running"].includes(status) && <button className="danger" disabled={readOnly || cancelling} onClick={() => onCancel(id)}>{cancelling ? "Requesting cancellation…" : "Cancel this task"}</button>}
      <div className="row">{runId && <RunLink id={runId} />}
        {products.map((product) => <Link key={str(product.product_id)} to={`/intel/reports/${encodeURIComponent(str(product.product_id))}`}>Open research memo{product.status ? ` (${str(product.status)})` : ""}</Link>)}</div>
      {text ? <Markdown text={text} /> : null}
      {(o.result || o.output) ? <details><summary className="small muted cursor-pointer">Structured result</summary><pre className="small" style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(o.result ?? fileResult, null, 2)}</pre></details> : active ? <p className="small muted">{o.status === "queued" ? "Waiting for a worker…" : o.status === "cancel_requested" ? "Cancellation requested. Waiting for the worker to stop…" : "Working…"} This page updates automatically.</p> : null}
    </div>
  );
}

export default function Tasks() {
  const location = useLocation();
  const taskBase = location.pathname.startsWith("/intel/") ? "/intel/tasks" : location.pathname.startsWith("/system/") ? "/system/tasks" : "/admin/tasks";
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const requestedOffset = Number(params.get("offset") ?? "0");
  const offset = Number.isSafeInteger(requestedOffset) && requestedOffset >= 0 ? Math.floor(requestedOffset / 50) * 50 : 0;
  const thread = params.get("thread_id");
  const { data, error, errorStatus, reload } = useApi<{ items: Investigation[] }>(`/intel/investigation-progress?limit=51&offset=${offset}${thread ? `&thread_id=${encodeURIComponent(thread)}` : ""}`);
  const { readOnly, toast, tokenValue } = useApp();
  const [refresh, setRefresh] = useState(0);
  const pending = useRef(new Set<string>());
  const [cancelling, setCancelling] = useState<string[]>([]);
  const act = useAction();
  const rows = data?.items ?? [];
  const shown = rows.slice(0, 50);
  const query = params.toString() ? `?${params}` : "";
  const page = (next: number) => setParams((previous) => { const value = new URLSearchParams(previous); if (next) value.set("offset", String(next)); else value.delete("offset"); return value; });
  useEffect(() => {
    if (data && !rows.length && offset) setParams((previous) => { const next = new URLSearchParams(previous); next.delete("offset"); return next; }, { replace: true });
  }, [data, offset, setParams]);
  async function cancel(taskId: string) {
    if (readOnly || pending.current.has(taskId)) return;
    pending.current.add(taskId); setCancelling([...pending.current]);
    try {
      const result = await act(() => api.post<{ cancelled: boolean }>(`/system/tasks/${encodeURIComponent(taskId)}/cancel`));
      if (result !== undefined) { toast(result.cancelled ? "Cancel requested" : "Task already finished", "info"); reload(); setRefresh((n) => n + 1); }
    } finally { pending.current.delete(taskId); setCancelling([...pending.current]); }
  }
  const recovering = useRef(false);
  if (data != null) recovering.current = rows.some((t) => statusClass(t.status) === "s-run" || ["queued", "cancel_requested"].includes(t.status ?? ""));
  if (errorStatus && [400, 401, 403, 404, 422].includes(errorStatus)) recovering.current = false;
  useInterval(reload, recovering.current ? 5_000 : null);
  return (
    <div>
      <PageHead title="Research tasks" sub="Private investigations, conversation responses and scheduled reviews. Outcomes come first; native execution history remains available." right={<button onClick={() => { reload(); setRefresh((n) => n + 1); }}>↻ Refresh</button>} />
      <p className="permission-notice">Start an investigation from <Link to="/intel/ask">Research</Link> or a finding’s Investigate action. Active tasks can be cancelled; completed task outputs retain their execution history.</p>
      {id && <Section title={rows.find(item => item.id === id)?.title ?? "Investigation result"} right={<Link to={`${taskBase}${query}`} className="small">close</Link>}><TaskOutput key={`${id}:${tokenValue}`} id={id} onFinished={reload} onCancel={cancel} cancelling={cancelling.includes(id)} refresh={refresh} /></Section>}
      {!data ? <Loading error={error} /> : rows.length === 0 ? <Empty>No tasks.</Empty> : (
        <div className="stack">{shown.map(item => <InvestigationCard key={`${item.execution_type}:${item.id}`} item={item} onChange={reload} />)}</div>
      )}
      {data && (offset > 0 || rows.length > 50) && <div className="row mt-3"><button disabled={!offset} onClick={() => page(Math.max(0, offset - 50))}>Previous</button><span className="small muted">Page {offset / 50 + 1}</span><button disabled={rows.length <= 50} onClick={() => page(offset + 50)}>Next</button></div>}
    </div>
  );
}
