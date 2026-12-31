import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useApi, useInterval } from "../../hooks";
import { ItemData } from "./StepUnits";
import { statusClass, type StepT } from "./RunTrace";
import "./workflowExplorer.css";

type Definition = { id: string; block: string; depends_on: string[]; input_from: string[]; fan_out: boolean };
export type FlowDefinition = { source: string; name: string; description?: string; steps: Definition[] };
type RecordT = { value?: unknown; unit_id?: string; unit_kind?: string; title?: string; url?: string; status?: string; drop_reason?: string; output_ref?: string; exclusions?: { rule: string; reason: string }[]; fan_index?: number; llm?: { model?: string; output?: unknown; outcome?: string; error?: string } };
type Attempt = { id: string; status: string; fan_index: number | null; input_count: number; output_count: number; started_at: string; ended_at?: string; detail: unknown };
type StageData = { coverage: string; total: number; retained: number; truncated: boolean; redacted: boolean; notes: string[]; records: RecordT[]; decision_counts: Record<string, number>; attempts: Attempt[] };
const titles: Record<string, string> = { sync: "Collect sources", normalise: "Normalize & attribute", intake: "Screen source material", cluster: "Group related developments", prefilter: "Screen relevance", triage: "Assess relevance", extract: "Extract claims", verify: "Check evidence integrity", rate: "Assess findings", features: "Prepare assessment context", gates_tier: "Assign priority", judge: "Review claims", revise: "Repair & reconcile", analyse: "Investigate & synthesize", publish_gate: "Review for publication", post: "Retain findings", route: "Rank for each audience", alert: "Assess notifications", send: "Deliver approved results", decision_log: "Record decisions" };
const label = (s: Definition) => titles[s.id] ?? s.id.replaceAll("_", " ");
const coverageLabels: Record<string, string> = { snapshot: "Recorded at execution", partial: "Partially recorded", unavailable: "Historical trace unavailable", legacy_ledger: "Legacy record ledger", retained_run_output: "Retained final output" };
const statusLabel = (s?: string) => s === "done" ? "passed" : s === "abstained" ? "no result" : s ?? "not recorded";
const json = (value: unknown) => JSON.stringify(value, null, 2);

export function WorkflowExplorer({ runId, steps, flow, running = false }: { runId: string; steps: StepT[]; flow?: FlowDefinition; running?: boolean }) {
  const [params, setParams] = useSearchParams();
  const [zoom, setZoom] = useState(1);
  const [query, setQuery] = useState("");
  const definitions = useMemo(() => {
    const declared = flow?.steps?.length ? flow.steps : Array.from(new Set(steps.map(s => s.step))).map(id => ({ id, block: id, depends_on: [], input_from: [], fan_out: false }));
    // Topological layout: never invent an edge from chronology when a definition is missing.
    const remaining = [...declared], ordered: Definition[] = [];
    while (remaining.length) {
      const index = remaining.findIndex(s => s.depends_on.every(d => !remaining.some(other => other.id === d)));
      ordered.push(...remaining.splice(index < 0 ? 0 : index, 1));
    }
    return ordered;
  }, [flow, steps]);
  const selected = definitions.find(s => s.id === params.get("stage")) ?? definitions[0];
  const select = (id: string) => setParams(old => { const next = new URLSearchParams(old); next.set("stage", id); return next; }, { replace: true });
  const summaries = new Map(steps.filter(s => s.fan_index == null).map(s => [s.step, s]));
  const width = 720, height = Math.max(145, Math.ceil(definitions.length / 3) * 145);
  const positions = new Map(definitions.map((s, i) => { const row = Math.floor(i / 3), col = row % 2 ? 2 - i % 3 : i % 3; return [s.id, { x: col * 240 + 12, y: row * 145 + 15 }]; }));
  if (!selected) return <p>No stages have been recorded for this run.</p>;
  return <section className="workflow-explorer" aria-label="Interactive workflow">
    <header className="flow-heading"><div><h2>Workflow flow</h2><p>Select a stage to inspect source records, outputs and exclusion decisions.</p></div><span className="badge">{definitions.length} stages</span></header>
    <p className="small muted">{flow?.source && flow.source !== "unavailable" ? "Dependencies come from this run’s recorded definition. Newer designs do not rewrite historical runs." : "Only recorded stages are available. Dependencies were not retained for this run."}</p>
    <div className="flow-layout">
      <div className="flow-map-panel">
        <div className="flow-toolbar"><input aria-label="Find stage" placeholder="Find a stage…" value={query} onChange={e => setQuery(e.target.value)} /><button aria-label="Zoom out" disabled={zoom <= .6} onClick={() => setZoom(z => Math.max(.6, z - .1))}>−</button><button onClick={() => setZoom(1)}>{Math.round(zoom * 100)}%</button><button aria-label="Zoom in" disabled={zoom >= 1.4} onClick={() => setZoom(z => Math.min(1.4, z + .1))}>+</button></div>
        <div className="flow-scroll" tabIndex={0} aria-label="Workflow dependency map">
          <div style={{ width: width * zoom, height: height * zoom }}><div className="flow-canvas" style={{ width, height, transform: `scale(${zoom})`, transformOrigin: "top left" }}>
            <svg className="flow-edges" width={width} height={height} aria-hidden="true"><defs><marker id="workflow-arrow" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto"><path d="M0,0 L0,6 L6,3 z" fill="currentColor" /></marker></defs>
              {definitions.flatMap(s => s.depends_on.map(from => {
                const a = positions.get(from), b = positions.get(s.id); if (!a || !b) return null;
                const same = a.y === b.y, forward = b.x > a.x;
                const x1 = same ? a.x + (forward ? 216 : 0) : a.x + 108, y1 = same ? a.y + 57 : a.y + 114;
                const x2 = same ? b.x + (forward ? 0 : 216) : b.x + 108, y2 = same ? b.y + 57 : b.y;
                const path = same ? `M${x1},${y1} L${x2},${y2}` : `M${x1},${y1} C${x1},${y1 + 16} ${x2},${y2 - 16} ${x2},${y2}`;
                return <path key={`${from}:${s.id}`} d={path} className={selected.id === s.id || selected.id === from ? "selected" : ""} markerEnd="url(#workflow-arrow)" />;
              }))}
            </svg>
            {definitions.map((s, i) => { const summary = summaries.get(s.id), pos = positions.get(s.id)!; const matches = !query || `${s.id} ${label(s)} ${s.block}`.toLowerCase().includes(query.toLowerCase()); return <button key={s.id} className={`flow-node ${statusClass(summary?.status)} ${selected.id === s.id ? "selected" : ""} ${matches ? "" : "dim"}`} style={{ left: pos.x, top: pos.y }} aria-pressed={selected.id === s.id} aria-label={`Stage ${i + 1}: ${label(s)} (${s.id})`} onClick={() => select(s.id)}>
              <span className="flow-node-top"><span>{String(i + 1).padStart(2, "0")}</span><span>{summary?.status ?? "not started"}</span></span><strong>{label(s)}</strong><span className="flow-node-code">{s.id}{s.fan_out ? " · fan-out" : ""}</span><span className="flow-node-counts">Input {summary?.in ?? "—"}<span>→</span>Output {summary?.out ?? "—"}</span>
            </button>; })}
          </div></div>
        </div>
        <p className="small muted">Counts are recorded stage summaries, not proof that every record was retained. Use the inspector for trace coverage.</p>
      </div>
      <StageInspector key={`${runId}:${selected.id}`} runId={runId} definition={selected} summary={summaries.get(selected.id)} onSelect={select} running={running} />
    </div>
  </section>;
}

function StageInspector({ runId, definition, summary, onSelect, running }: { runId: string; definition: Definition; summary?: StepT; onSelect: (id: string) => void; running: boolean }) {
  const [view, setView] = useState("input"), [page, setPage] = useState(0), [attempt, setAttempt] = useState("");
  const { data, error, reload } = useApi<StageData>(`/system/runs/${encodeURIComponent(runId)}/stages/${encodeURIComponent(definition.id)}?view=${view}&offset=${page * 25}&limit=25${attempt ? `&attempt=${encodeURIComponent(attempt)}` : ""}`);
  useInterval(reload, running ? 3000 : null);
  return <aside className="stage-inspector" aria-label={`Inspect ${definition.id}`}>
    <div className="row between"><span className="small muted">STAGE INSPECTOR</span><button onClick={reload}>Refresh{running ? " live stage" : ""}</button></div>
    <h3>{label(definition)}</h3><code>{definition.block}</code>
    <div className="stage-metrics"><span>Status<strong>{summary?.status ?? "not started"}</strong></span><span>Inputs<strong>{summary?.in ?? "—"}</strong></span><span>Outputs<strong>{summary?.out ?? "—"}</strong></span></div>
    {!!definition.depends_on.length && <p className="small">Upstream: {definition.depends_on.map(id => <button className="stage-link" key={id} onClick={() => onSelect(id)}>{id}</button>)}</p>}
    <div className="stage-tabs" role="tablist" aria-label="Stage data">{[["input", "Inputs"], ["output", "Outputs"], ["filtered", "Filtered / no result"], ["records", "Record decisions"]].map(([id, title]) => <button key={id} role="tab" aria-selected={view === id} onClick={() => { setView(id); setPage(0); }}>{title}</button>)}</div>
    {!data ? <p role={error ? "alert" : "status"}>{error ? String(error) : "Loading recorded stage data…"}</p> : <>
      <div className={`trace-coverage ${data.coverage === "snapshot" ? "complete" : "partial"}`}>{coverageLabels[data.coverage] ?? data.coverage}</div>
      {data.notes.map(note => <p className="small muted" key={note}>{note}</p>)}
      {data.truncated && <p className="small" role="status">Snapshot limits apply: {data.retained} retained records of {data.total}; large values may also be shortened.</p>}
      {data.redacted && <p className="small muted">Credential fields are redacted.</p>}
      <p className="small">{data.total} recorded {view === "filtered" ? "exclusions / failures" : "records"}{!!Object.keys(data.decision_counts).length && <span className="muted"> · {Object.entries(data.decision_counts).map(([k, v]) => `${v} ${statusLabel(k)}`).join(" · ")}</span>}</p>
      {data.records.length === 0 && data.coverage === "snapshot" && <p className="stage-empty">{view === "input" ? "This invocation recorded no incoming values. It may read its sources from storage; inspect Outputs and Record decisions." : view === "output" ? "No outgoing values were recorded." : "No matching record decisions."}</p>}
      <div className="stage-records">{data.records.map((record, i) => <RecordCard key={`${record.unit_id ?? "value"}:${page}:${i}`} record={record} />)}</div>
      {(page > 0 || (page + 1) * 25 < data.retained) && <div className="row between"><button disabled={page === 0} onClick={() => setPage(p => p - 1)}>Previous records</button><span className="small">Page {page + 1}</span><button disabled={(page + 1) * 25 >= data.retained} onClick={() => setPage(p => p + 1)}>Next records</button></div>}
      <details className="stage-details"><summary>Attempts, diagnostics and recorded counts ({data.attempts.length})</summary>
        <label className="small">Inspect invocation<select aria-label="Inspect invocation" value={attempt} onChange={e => { setAttempt(e.target.value); setPage(0); }}><option value="">Latest invocation per fan-out unit</option>{data.attempts.map(a => <option key={a.id} value={a.id}>{a.fan_index == null ? "Stage" : `Fan ${a.fan_index}`} · {a.status} · {a.started_at}</option>)}</select></label>
        {data.attempts.filter(a => !attempt || a.id === attempt).map(a => <details key={a.id}><summary>{a.fan_index == null ? "Stage" : `Fan ${a.fan_index}`} · {a.status} · {a.input_count} → {a.output_count}</summary><pre>{json(a.detail)}</pre></details>)}
      </details>
    </>}
  </aside>;
}

function RecordCard({ record }: { record: RecordT }) {
  const [showSource, setShowSource] = useState(false);
  const name = record.title || record.unit_id || (typeof record.value === "string" ? record.value : "Recorded value");
  const internal = record.unit_kind === "insight" && record.unit_id ? `/intel/insight/${encodeURIComponent(record.unit_id)}` : null;
  return <article className="stage-record"><div className="row between"><strong>{internal ? <Link to={internal}>{name}</Link> : name}</strong>{record.status && <span className={`badge ${record.status === "done" ? "ok" : "warn"}`}>{statusLabel(record.status)}</span>}</div>
    {record.unit_kind && <p className="small muted">{record.unit_kind} · {record.unit_id}</p>}
    {record.drop_reason && <p className="stage-reason">{record.drop_reason}</p>}{record.exclusions?.map((e, i) => <p className="small" key={i}>{e.rule}: {e.reason}</p>)}
    {record.output_ref && <p className="small">Output reference: <code>{record.output_ref}</code></p>}
    {record.value !== undefined && <details><summary>Recorded {typeof record.value === "object" ? "fields" : "value"}</summary><pre>{json(record.value)}</pre></details>}
    {record.llm && <details><summary>Latest model receipt · {record.llm.model} · {record.llm.outcome}</summary>{record.llm.error && <p role="alert">{record.llm.error}</p>}<pre>{record.llm.output == null ? "Model response was not retained." : json(record.llm.output)}</pre></details>}
    {record.unit_kind === "item" && record.unit_id && <details onToggle={e => setShowSource(e.currentTarget.open)}><summary>Current retained source text & raw data</summary>{showSource && <ItemData itemId={record.unit_id} />}</details>}
    {record.url && /^https?:\/\//.test(record.url) && <a href={record.url} target="_blank" rel="noreferrer">Open original source ↗</a>}
  </article>;
}
