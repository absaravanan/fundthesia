import { QueuedPreview } from "./QueuedPreview";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { useApi, useAuthorityScopeKey } from "../../hooks";
import { SelectField, SelectOption } from "../SelectField";
import { Markdown } from "../intel/Markdown";
import { Loading } from "../ui";
import type { MonitoringReferences, ReviewItem } from "./monitorTypes";

interface Choice { id: string; title: string; priority?: string; assumption_id?: string; snapshot_id?: string; sample?: boolean; state?: string; currency?: string; visibility?: string; start?: string; end?: string; report_export_allowed?: boolean }
interface ReportOptions {
  fund_id: string; snapshot_id: string | null; snapshots: Choice[]; findings: Choice[];
  assumptions: Choice[]; decisions: Choice[]; private_decisions: Choice[]; approved_selections: Choice[];
  observation_checks: Choice[]; reviews: ReviewItem[]; occurrences: Choice[]; valuation_runs: Choice[]; scenario_runs: Choice[]; performance_records: Choice[]; limitations: string[];
}
interface Preview {
  export_allowed: boolean; body: string; preview_hash: string; sharing: string; blockers: { finding_id: string; reason: string }[];
  inputs: Record<string, unknown>; dependency_status: { warnings: { input_id: string; message: string }[] };
  verification: { method: string; scope: string; numeric_claims: unknown[] };
}
type Key = "finding_ids" | "assumption_ids" | "decision_ids" | "private_decision_ids" | "approved_selection_ids" | "observation_check_ids" | "review_item_ids" | "occurrence_ids" | "valuation_run_ids" | "scenario_run_ids" | "performance_record_ids";
type Selection = Record<Key, string[]>;
interface Action { kind: string; record_id: string; rationale: string }
const empty = (): Selection => ({ finding_ids: [], assumption_ids: [], decision_ids: [], private_decision_ids: [], approved_selection_ids: [], observation_check_ids: [], review_item_ids: [], occurrence_ids: [], valuation_run_ids: [], scenario_run_ids: [], performance_record_ids: [] });
function localTime(date: Date) { return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, -1); }

export function InvestmentReportBuilder(props: Parameters<typeof InvestmentReportBuilderContents>[0]) {
  const scope = useAuthorityScopeKey();
  return <InvestmentReportBuilderContents key={scope} {...props} />;
}

function InvestmentReportBuilderContents({ initialFund, previousReportId, onClose, onSaved }: { initialFund?: string; previousReportId?: string; onClose: () => void; onSaved: (id: string) => void }) {
  const { configuration, audience: activeAudience, me, isOperator, readOnly, asOf } = useApp();
  const refs = useApi<MonitoringReferences>("/intel/investments/references");
  const previous = useApi<{ id: string; title: string; fund_id: string; audience: string; visibility: string; period_start: string }>(previousReportId ? `/intel/reports/${encodeURIComponent(previousReportId)}` : null);
  const audiences = configuration?.settings.audiences.filter(row => row.presentation === "investment" && me?.audiences?.includes(row.id)) ?? [];
  const [fund, setFund] = useState(initialFund ?? "");
  const [audience, setAudience] = useState(audiences.some(row => row.id === activeAudience) ? activeAudience : "");
  const [visibility, setVisibility] = useState("private");
  const [title, setTitle] = useState("Investment meeting brief");
  const [start, setStart] = useState(() => localTime(new Date(Date.now() - 7 * 86400000)));
  const [cutoff, setCutoff] = useState(() => localTime(new Date()));
  const [retainedTimes, setRetainedTimes] = useState<{ start: string; cutoff: string; period_start: string; knowledge_cutoff: string } | null>(null);
  const [snapshot, setSnapshot] = useState("");
  const cutoffEpoch = Date.parse(cutoff);
  const cutoffISO = retainedTimes?.cutoff === cutoff ? retainedTimes.knowledge_cutoff : Number.isFinite(cutoffEpoch) ? new Date(cutoffEpoch).toISOString() : "";
  const query = new URLSearchParams({ fund_id: fund, audience, visibility, knowledge_cutoff: cutoffISO });
  if (snapshot) query.set("snapshot_id", snapshot);
  const options = useApi<ReportOptions>(fund && audience && cutoffISO ? `/intel/investments/reports/options?${query}` : null);
  const [performanceWindows, setPerformanceWindows] = useState<Record<string, { start: string; end: string }>>({});
  const [selection, setSelection] = useState<Selection>(empty);
  const [actions, setActions] = useState<Record<string, Action>>({});
  const [preview, setPreview] = useState<Preview | null>(null);
  const [consent, setConsent] = useState(false);
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false), key = useRef<string>(crypto.randomUUID());
  const [preparedSelection, setPreparedSelection] = useState<Record<string, unknown> | null>(null);
  const canWrite = !readOnly && !asOf && ["analyst", "operator", "admin"].includes(me?.role ?? "") && (!previousReportId || !!previous.data) && (visibility !== "workspace" || isOperator);
  useEffect(() => { if (!snapshot && options.data?.snapshot_id) setSnapshot(options.data.snapshot_id); }, [options.data, snapshot]);
  useEffect(() => { if (previous.data) { setFund(previous.data.fund_id); setAudience(previous.data.audience); setVisibility(previous.data.visibility); setTitle(`${previous.data.title} · revised`.slice(0, 200)); setStart(localTime(new Date(previous.data.period_start))); } }, [previous.data]);
  function invalidate() { setPreparedSelection(null); setPreview(null); setConsent(false); setFailure(""); key.current = crypto.randomUUID(); }
  function resetSources() { invalidate(); setPerformanceWindows({}); setSelection(empty()); setActions({}); }
  function toggle(field: Key, identifier: string, checked: boolean) {
    invalidate();
    setSelection(old => {
      const next = { ...old, [field]: checked ? [...old[field], identifier] : old[field].filter(id => id !== identifier) };
      if (field === "observation_check_ids" && checked) {
        const assumption = options.data?.observation_checks.find(row => row.id === identifier)?.assumption_id;
        if (assumption && !next.assumption_ids.includes(assumption)) next.assumption_ids = [...next.assumption_ids, assumption];
      }
      if (field === "assumption_ids" && !checked) next.observation_check_ids = next.observation_check_ids.filter(id => options.data?.observation_checks.find(row => row.id === id)?.assumption_id !== identifier);
      return next;
    });
    if (!checked) setActions(old => Object.fromEntries(Object.entries(old).map(([id, action]) => [id, action.record_id === identifier ? { ...action, record_id: "" } : action])));
  }
  function updateAction(finding: string, values: Partial<Action>) {
    invalidate();
    setActions(old => ({ ...old, [finding]: { ...(old[finding] ?? { kind: "review_item", record_id: "", rationale: "" }), ...values } }));
    if (values.record_id) {
      const kind = values.kind ?? actions[finding]?.kind ?? "review_item";
      const field = ({ review_item: "review_item_ids", approved_decision: "decision_ids", private_decision: "private_decision_ids", approved_selection: "approved_selection_ids" } as Record<string, Key>)[kind];
      if (field) setSelection(old => ({ ...old, [field]: old[field].includes(values.record_id!) ? old[field] : [...old[field], values.record_id!] }));
    }
  }
  function body() {
    return { title, fund_id: fund, snapshot_id: snapshot, audience, visibility, previous_report_id: previousReportId ?? null, period_start: retainedTimes?.start === start ? retainedTimes.period_start : new Date(start).toISOString(), knowledge_cutoff: cutoffISO,
      ...selection, performance_windows: selection.performance_record_ids.flatMap(record_id => performanceWindows[record_id] ? [{ record_id, ...performanceWindows[record_id] }] : []), actions: selection.finding_ids.flatMap(id => actions[id]?.record_id ? [{ finding_id: id, ...actions[id] }] : []) };
  }
  function restoreQueued(value: Record<string, unknown>) {
    const retained = value as ReturnType<typeof body>;
    if (retained.previous_report_id !== (previousReportId ?? null)) {
      setFailure("This queued preview belongs to another report revision. Open the matching revision before restoring it.");
      return false;
    }
    invalidate();
    setRetainedTimes({ start: localTime(new Date(retained.period_start)), cutoff: localTime(new Date(retained.knowledge_cutoff)), period_start: retained.period_start, knowledge_cutoff: retained.knowledge_cutoff });
    setTitle(retained.title); setFund(retained.fund_id); setAudience(retained.audience); setVisibility(retained.visibility);
    setStart(localTime(new Date(retained.period_start))); setCutoff(localTime(new Date(retained.knowledge_cutoff))); setSnapshot(retained.snapshot_id);
    setSelection(Object.fromEntries(Object.keys(empty()).map(field => [field, retained[field as Key]])) as Selection);
    setPerformanceWindows(Object.fromEntries(retained.performance_windows.map(window => [window.record_id, { start: window.start, end: window.end }])));
    setActions(Object.fromEntries(retained.actions.map(action => [action.finding_id, { kind: action.kind, record_id: action.record_id, rationale: action.rationale }])));
    return true;
  }
  async function prepare() {
    if (lock.current || !canWrite) return;
    lock.current = true; setBusy(true); setFailure("");
    try { setPreview(await api.post<Preview>("/intel/investments/reports/preview", body())); setPreparedSelection(null); setConsent(false); }
    catch (e) { setFailure(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  async function save() {
    if (lock.current || !preview || !canWrite || preview.blockers.length || (visibility === "workspace" && !consent)) return;
    lock.current = true; setBusy(true); setFailure("");
    try { const result = await api.post<{ id: string }>("/intel/investments/reports", { ...(preparedSelection ?? body()), expected_preview_hash: preview.preview_hash, consent_shared_selection: consent, idempotency_key: key.current }); onSaved(result.id); }
    catch (e) { setFailure(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  const groups: [Key, string, Choice[]][] = options.data ? [
    ["finding_ids", "Developments", options.data.findings], ["assumption_ids", "Approved assumptions", options.data.assumptions],
    ["decision_ids", "Approved workspace decisions", options.data.decisions],
    ...visibility === "private" ? [["private_decision_ids", "Your unapproved decision drafts", options.data.private_decisions], ["approved_selection_ids", "Accessible approved participant selections", options.data.approved_selections]] as [Key, string, Choice[]][] : [],
    ["observation_check_ids", "Recorded financial checks", options.data.observation_checks],
    ["review_item_ids", "Accountable human reviews", options.data.reviews.map(row => ({ id: row.id, title: `${row.title} · ${row.status} · ${row.assignee_name}` }))],
    ["occurrence_ids", "Monitor occurrences", options.data.occurrences],
    ["valuation_run_ids", "Frozen valuation runs", options.data.valuation_runs],
    ["scenario_run_ids", "Frozen portfolio scenario runs", options.data.scenario_runs],
    ["performance_record_ids", "Accepted provider performance", options.data.performance_records],
  ] : [];
  return <form className="panel stack" onSubmit={e => { e.preventDefault(); prepare(); }}>
    <h2>Create investment meeting brief</h2><p className="small muted">Choose an accepted snapshot and explicit research records. The deterministic report preserves these inputs and their coverage. Later corrections add warnings; they do not rewrite the saved report.</p>
    {previousReportId && <p className="small muted">Create a new revision of <Link to={`/intel/reports/${encodeURIComponent(previousReportId)}`}>{previous.data?.title ?? "the selected report"}</Link>. Select current eligible inputs; the earlier report remains unchanged.</p>}
    {previousReportId && !previous.data && <Loading error={previous.error} />}
    <fieldset className="stack border-0 p-0 m-0 min-w-0" disabled={busy || !canWrite}>
      <label>Title<input required minLength={3} maxLength={200} value={title} onChange={e => { setTitle(e.target.value); invalidate(); }} /></label>
      <div className="row"><label>Fund<SelectField value={fund} disabled={!!previousReportId} onValueChange={value => { setFund(value); setSnapshot(""); resetSources(); }}><SelectOption value="">Choose fund</SelectOption>{refs.data?.funds.map(row => <SelectOption key={row.id} value={row.id}>{row.name}</SelectOption>)}</SelectField></label><label>Research focus<SelectField value={audience} disabled={!!previousReportId} onValueChange={value => { setAudience(value); resetSources(); }}><SelectOption value="">Choose investment focus</SelectOption>{audiences.map(row => <SelectOption key={row.id} value={row.id}>{row.name}</SelectOption>)}</SelectField></label><label>Visibility<SelectField value={visibility} disabled={!!previousReportId} onValueChange={value => { setVisibility(value); resetSources(); }}><SelectOption value="private">Private</SelectOption>{(isOperator || visibility === "workspace") && <SelectOption value="workspace">Workspace</SelectOption>}</SelectField></label></div>
      <div className="row"><label>Reporting window starts<input required type="datetime-local" step="0.001" value={start} onChange={e => { setStart(e.target.value); invalidate(); }} /></label><label>Knowledge cutoff<input required type="datetime-local" step="0.001" value={cutoff} onChange={e => { setCutoff(e.target.value); setSnapshot(""); resetSources(); }} /></label></div>
      <p className="small muted">The cutoff bounds what was known. A report using an earlier cutoff is saved now as a retrospective record.</p>
      {refs.error && <p role="alert">{refs.error}</p>}{fund && audience && !options.data && <Loading error={options.error} />}
      {options.data && <><label>Accepted holdings snapshot<SelectField value={snapshot} onValueChange={value => { setSnapshot(value); resetSources(); }}><SelectOption value="">Choose snapshot</SelectOption>{snapshot && !options.data.snapshots.some(row => row.id === snapshot) && <SelectOption value={snapshot}>Retained selected snapshot · {snapshot}</SelectOption>}{options.data.snapshots.map(row => <SelectOption key={row.id} value={row.id}>{row.title}</SelectOption>)}</SelectField></label>
        {options.data.snapshots.length === 0 && <p className="small muted">No accepted snapshot at this cutoff. Reconcile holdings in Sources & integrations before creating this brief.</p>}
        <p className="small muted">{visibility === "workspace" ? "Only shared findings, approved records, shared reviews and explicitly shared model runs are available." : "Private reports may include your permitted personal context, your own drafts, and participant-only approved selections."} Selecting a financial check also includes its approved assumption. Model runs keep their own original snapshots, prices, assumptions and coverage.</p>
        {groups.map(([field, label, choices]) => <details key={field} open={field === "finding_ids"}><summary>{label} ({selection[field].length} selected)</summary><div className="stack" style={{ maxHeight: 300, overflowY: "auto" }}>{choices.length === 0 && <p className="small muted">No eligible recent records in this scope.</p>}{[...choices, ...selection[field].filter(id => !choices.some(row => row.id === id)).map(id => ({ id, title: `Selected record outside recent choices · ${id}` } as Choice))].map(row => <label className="row small" key={row.id}><input type="checkbox" checked={selection[field].includes(row.id)} disabled={(field === "valuation_run_ids" || field === "scenario_run_ids" || field === "performance_record_ids") && selection[field].length >= 10 && !selection[field].includes(row.id)} onChange={e => toggle(field, row.id, e.target.checked)} />{row.title}{row.priority ? ` · Fund review ${row.priority}` : ""}{row.currency && <span className="badge">{row.currency}</span>}{row.report_export_allowed === false && <span className="badge warn">Report export restricted</span>}{row.sample && <span className="badge warn">Sample inputs</span>}{row.snapshot_id && row.snapshot_id !== snapshot && <span className="badge warn">Different snapshot · historical context</span>}</label>)}</div></details>)}
        {selection.performance_record_ids.length > 0 && <section className="stack"><h3>Provider performance valuation windows</h3><p className="small muted">Use exact source boundaries. Each record is kept separate; no returns are combined across providers. The brief supports at most 120 selected periods and 2000 provider contribution rows. Blank or partial coverage stays unavailable.</p>{selection.performance_record_ids.map(id => { const source = options.data!.performance_records.find(row => row.id === id); const window = performanceWindows[id] ?? { start: source?.start ?? "", end: source?.end ?? "" }; return <div className="panel stack" key={id}><strong>{source?.title ?? id}</strong><div className="row"><label>Performance start valuation date<input type="date" required value={window.start} onChange={event => { invalidate(); setPerformanceWindows(old => ({ ...old, [id]: { ...window, start: event.target.value } })); }} /></label><label>Performance end valuation date<input type="date" required value={window.end} onChange={event => { invalidate(); setPerformanceWindows(old => ({ ...old, [id]: { ...window, end: event.target.value } })); }} /></label></div></div>; })}</section>}
        {selection.finding_ids.length > 0 && <section className="stack"><h3>Accountable action for each development</h3><p className="small muted">Material or unknown relevance needs an assigned finding-linked review, an approved decision, or a resolved review with an explicit no-action rationale. Linked action records are included in the frozen selection. <Link to={`/intel/book?fund=${encodeURIComponent(fund)}&view=reviews`}>Manage review resolutions →</Link></p>
          {selection.finding_ids.map(id => {
            const action = actions[id] ?? { kind: "review_item", record_id: "", rationale: "" };
            const finding = options.data!.findings.find(row => row.id === id);
            const choices = action.kind === "review_item" ? options.data!.reviews.filter(row => row.finding_id === id).map(row => ({ id: row.id, title: `${row.title} · ${row.status}` })) : action.kind === "approved_decision" ? options.data!.decisions : action.kind === "private_decision" ? options.data!.private_decisions : options.data!.approved_selections;
            return <div key={id} className="card stack"><strong>{finding?.title ?? "Selected development"}</strong><SelectField aria-label="Action type" value={action.kind} onValueChange={value => updateAction(id, { kind: value, record_id: "" })}><SelectOption value="review_item">Finding-linked human review</SelectOption><SelectOption value="approved_decision">Approved workspace decision</SelectOption>{visibility === "private" && <SelectOption value="private_decision">Your unapproved decision draft</SelectOption>}{visibility === "private" && <SelectOption value="approved_selection">Approved participant selection</SelectOption>}</SelectField><SelectField aria-label="Action record" value={action.record_id} onValueChange={value => updateAction(id, { record_id: value })}><SelectOption value="">Choose accountable record</SelectOption>{choices.map(row => <SelectOption key={row.id} value={row.id}>{row.title}</SelectOption>)}</SelectField><label>Why this action addresses the development<textarea required={!!action.record_id} minLength={20} maxLength={2000} value={action.rationale} onChange={e => updateAction(id, { rationale: e.target.value })} /></label></div>;
          })}
        </section>}
        {options.data.limitations.map(text => <p key={text} className="small muted">{text}</p>)}
      </>}
      <div className="row"><button type="submit" disabled={busy || !snapshot || !fund || !audience}>{busy ? "Preparing…" : "Preview frozen report"}</button><button type="button" disabled={busy} onClick={onClose}>Cancel</button></div>
      {canWrite && <QueuedPreview<Preview> kind="reports" disabled={busy} selection={snapshot && fund && audience && cutoffISO && Number.isFinite(Date.parse(start)) ? body() : null} onRestore={restoreQueued} onUnavailable={() => { setPreview(null); setPreparedSelection(null); setConsent(false); }} onReady={(value, submitted) => { setPreparedSelection(submitted); setPreview(value); setConsent(false); setFailure(""); key.current = String(submitted.idempotency_key); }} />}
      {failure && <p className="error-box" role="alert">{failure}</p>}
      {preview && <section className="stack"><h3>Review exact report selection</h3><p className="small muted">Frozen knowledge cutoff: {String(preparedSelection?.knowledge_cutoff ?? cutoffISO)}</p><p className="small muted">{preview.sharing}</p>{!preview.export_allowed && <p className="banner small">This brief can be viewed here. Current provider policy restricts report exports.</p>}{preview.blockers.length > 0 && <div role="alert" className="error-box"><strong>Accountability needs attention</strong><ul>{preview.blockers.map(row => <li key={row.finding_id}>{row.reason}</li>)}</ul></div>}{preview.dependency_status.warnings.map((row, index) => <p key={index} className="badge warn">{row.message}</p>)}<div className="panel" style={{ maxHeight: "70vh", overflowY: "auto" }}><Markdown text={preview.body} /></div><details><summary>Frozen scope and numerical provenance</summary><p className="small muted">{preview.verification.scope}</p><pre className="small" style={{ overflow: "auto", maxHeight: 350 }}>{JSON.stringify({ inputs: preview.inputs, verification: preview.verification }, null, 2)}</pre></details>
        {visibility === "workspace" && <label><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} />I reviewed this exact selection and authorize saving it for workspace members with this research focus.</label>}
        <button type="button" disabled={busy || preview.blockers.length > 0 || (visibility === "workspace" && !consent)} onClick={save}>{visibility === "workspace" ? "Save workspace meeting brief" : "Save private meeting brief"}</button>
      </section>}
    </fieldset>
  </form>;
}
