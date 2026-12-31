import { WorkflowExplorer, type FlowDefinition } from "../../components/intel/WorkflowExplorer";
import { isResearchLocation } from "../../navigation";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router";
import { api, streamEvents } from "../../api";
import { RunTrace, statusClass, type StepT } from "../../components/intel/RunTrace";
import { Kv, Loading, PageHead, Section } from "../../components/ui";
import { useApp } from "../../context";
import { arr, dt, obj, str, usd } from "../../format";
import { useAction, useApi, useInterval } from "../../hooks";
import { RunStatus } from "./Runs";

interface RunT { flow?: FlowDefinition; kind?: string; conversation_id?: string; answer?: string; id?: string; preset?: string; status?: string; cost_usd?: number; fingerprint?: string; graph?: string; steps?: StepT[]; as_of?: string; started_at?: string; finished_at?: string; error?: string }

export default function Run() {
  const { id = "" } = useParams();
  const { tokenValue } = useApp();
  return <RunViewer key={`${id}:${tokenValue}`} />;
}

function RunViewer() {
  const location = useLocation();
  const research = location.pathname.startsWith("/intel/");
  const supplied = location.state?.from;
  const validFrom = typeof supplied === "string" && (research ? isResearchLocation(supplied) : /^\/(?:admin|system)\/(?:runs|tasks)(?:[/?#]|$)/.test(supplied));
  const from = validFrom ? supplied : research ? "/intel/tasks" : "/admin/runs";
  const backLabel = /\/tasks(?:[/?#]|$)/.test(from) ? (research ? "← Research tasks" : "← Tasks") : /\/reports\//.test(from) ? "← Report" : /\/ask(?:[/?#]|$)/.test(from) ? "← Conversation" : "← Runs";
  const { id = "" } = useParams();
  const { data, error, errorStatus, reload, setData } = useApi<RunT>(`/system/runs/${encodeURIComponent(id)}`);
  const { readOnly, isOperator, toast } = useApp();
  const act = useAction();
  const pending = useRef(false);
  const [busy, setBusy] = useState(false);
  const [connection, setConnection] = useState(0);
  const [events, setEvents] = useState<{ event: string; data: unknown; at: Date }[]>([]);
  const [live, setLive] = useState<"idle" | "live" | "ended" | "error">("idle");
  const running = statusClass(data?.status) === "s-run" || data?.status === "queued";
  const recovering = useRef(false);
  if (data != null) recovering.current = running;
  if (errorStatus && [400, 401, 403, 404, 422].includes(errorStatus)) recovering.current = false;
  useInterval(reload, recovering.current ? 3_000 : null);
  async function mutate(action: "cancel" | "resume") {
    if (pending.current || readOnly || !isOperator) return;
    pending.current = true; setBusy(true);
    try {
      const result = await act(() => api.post<{ cancelled?: boolean; status?: string }>(`/system/runs/${encodeURIComponent(id)}/${action}`));
      if (result !== undefined) {
        toast(action === "resume" ? "Resume queued" : result.cancelled ? "Cancel requested" : "Run already finished", "info");
        if (action === "resume") setData((current) => current ? { ...current, status: result.status ?? "queued" } : current);
        reload();
      }
    }
    finally { pending.current = false; setBusy(false); }
  }
  useEffect(() => {
    if (!running) return;
    const ctl = new AbortController();
    setLive("live");
    streamEvents(`/system/runs/${encodeURIComponent(id)}/events`, (event, payload) => {
      setEvents((e) => [...e.slice(-199), { event, data: payload, at: new Date() }]);
      const p = obj(payload);
      if (["step", "step_start", "step_end"].includes(event) && p.step) {
        setData((cur) => {
          if (!cur) return cur;
          const steps = arr<StepT>(cur.steps);
          const i = steps.findIndex((s) => s.step === p.step && (s.fan_index ?? null) === (p.fan_index ?? null));
          const upd: StepT = { ...(i >= 0 ? steps[i] : { step: str(p.step) }), fan_index: (p.fan_index as number | null) ?? null, status: str(p.status ?? (event === "step_start" ? "running" : steps[i]?.status)), out: ((p.out ?? p.items_out) as number) ?? steps[i]?.out };
          return { ...cur, steps: i >= 0 ? steps.map((s, k) => (k === i ? upd : s)) : [...steps, upd] };
        });
      }
      if (event === "run_end") { setLive("ended"); reload(); }
    }, ctl.signal).then(() => { if (!ctl.signal.aborted) setLive((l) => (l === "live" ? "ended" : l)); }).catch((e) => { if (!ctl.signal.aborted) { setLive("error"); console.warn(e); } });
    return () => ctl.abort();
  }, [id, running, connection]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!data) return <><Loading error={error} />{error && <button onClick={reload}>Retry loading run</button>}</>;
  const steps = arr<StepT>(data.steps);
  const done = steps.filter((s) => s.fan_index == null && statusClass(s.status) === "s-ok").length;
  const total = steps.filter((s) => s.fan_index == null).length;
  return (
    <div>
      <PageHead title={<>Run <span className="mono">{data.id ?? id}</span></>} sub={<Link to={from} state={validFrom ? location.state?.fromState : undefined}>{backLabel}</Link>}
        right={<div className="row"><button onClick={() => { reload(); setConnection((n) => n + 1); }}>↻ Refresh</button>
          <button className="danger" disabled={busy || readOnly || !isOperator || !running || data.kind === "agent"} onClick={() => mutate("cancel")}>■ Cancel</button>
          <button disabled={busy || readOnly || !isOperator || running || data.kind === "agent" || !["failed", "cancelled", "paused", "interrupted"].includes(data.status ?? "")} onClick={() => mutate("resume")}>▶ Resume</button>
        </div>} />
      <Section title="Run">
        <div className="row" style={{ gap: 16 }}>
          <RunStatus s={data.status} />
          <span className="small">{done}/{total} steps</span>
          {running && live === "live" && <span className="badge warn" role="status">◌ live</span>}
          {running && live === "error" && <span className="badge bad">Live updates disconnected — polling for changes. Refresh to reconnect.</span>}
        </div>
        <div style={{ marginTop: 8 }}>
          <Kv entries={[["preset", data.preset], ["cost", usd(data.cost_usd, 4)], ["fingerprint", data.fingerprint && <code>{data.fingerprint}</code>],
            ["as of", data.as_of && dt(data.as_of)], ["started", data.started_at && dt(data.started_at)], ["finished", data.finished_at && dt(data.finished_at)], ["error", data.error]]} />
        </div>
      </Section>
      {data.conversation_id && <Section title="Conversation"><Link to={`/intel/ask/${data.conversation_id}`}>Return to conversation</Link><p className="small muted">Agent responses and any pending questions or approvals are available in the conversation.</p></Section>}
      {data.kind !== "agent" && <WorkflowExplorer runId={data.id ?? id} steps={steps} flow={data.flow} running={running} />}
      <Section title={data.kind === "agent" ? "Tool steps" : "Recorded stage details"}>
        <details open={data.kind === "agent"}><summary>Show sequential trace</summary><RunTrace steps={steps} runId={data.id ?? id} /></details>
        {data.graph && <details style={{ marginTop: 10 }}><summary>Mermaid graph source</summary><pre className="small" style={{ whiteSpace: "pre-wrap" }}>{data.graph}</pre></details>}
      </Section>
      {events.length > 0 && (
        <Section title={`Live events (${events.length})`}>
          <ul className="small mono" style={{ margin: 0, paddingLeft: 0, listStyle: "none", maxHeight: 240, overflow: "auto" }}>
            {events.slice().reverse().map((e, k) => <li key={k}><span className="muted">{e.at.toLocaleTimeString()}</span> <b>{e.event}</b> {str(e.data).slice(0, 200)}</li>)}
          </ul>
        </Section>
      )}
    </div>
  );
}
