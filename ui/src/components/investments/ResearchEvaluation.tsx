import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { dt, num, pct } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { SelectField, SelectOption } from "../SelectField";
import { TableRegion, Empty, Loading, Section } from "../ui";
import { EvidenceSelection } from "./EvidenceSelection";

type Tri = "unknown" | "yes" | "no";
type Dimension = "relevance" | "novelty" | "duplication" | "required_follow_up";
const dimensions: [Dimension, string][] = [["relevance", "Relevant to this fund scope"], ["novelty", "Adds new information"], ["duplication", "Duplicates a known development"], ["required_follow_up", "Requires analyst follow-up"]];
interface Protocol { id: string; fund_id: string; owner_id: string; evaluator_id: string; visibility: string; protocol_hash: string; recorded_at: string; settings: {
  title: string; entity_ids: string[]; insight_types: string[]; window_start: string; window_end: string; mode: string; split: string; include_samples: boolean; top_k: number; rationale: string; rubric: Record<string, string>;
} }
interface Finding { story_id: string; finding_id: string; revision: number; claim: string; tier: string | null; available_at: string; sample_inputs: boolean }
interface Label { id: string; kind: string; subject_key: string; previous_id: string | null; evaluator_id: string; recorded_at: string; payload: Record<string, string | boolean | number | null> }
interface Detail { protocol: Protocol; cohort: { id: string; content_hash: string; recorded_at: string; inputs: { universe: Finding[]; ranking: string[]; exclusions: Record<string, number>; sample_inputs: boolean; coverage: string } } | null;
  labels: Label[]; result: { id: string; eval_run_id: string; content_hash: string; inputs: { metrics: Record<string, unknown>; qualifications: string[] } } | null }
interface References { funds: { id: string; name: string }[]; subjects: { id: string; name: string; kind: string }[]; evaluators: { id: string; name: string }[] }
type Act = (fn: () => Promise<unknown>, refresh?: () => void) => Promise<void>;
const key = () => crypto.randomUUID();
const tri = (v: unknown): Tri => v === true ? "yes" : v === false ? "no" : "unknown";
const bool = (v: Tri) => v === "unknown" ? null : v === "yes";
const local = (offset: number) => { const date = new Date(Date.now() + offset); return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16); };

function LabelEditor({ entry, prior, disabled, onSave }: { entry: Finding; prior?: Label; disabled: boolean; onSave: (body: Record<string, unknown>) => void }) {
  const [values, setValues] = useState<Record<Dimension, Tri>>({ relevance: tri(prior?.payload.relevance), novelty: tri(prior?.payload.novelty), duplication: tri(prior?.payload.duplication), required_follow_up: tri(prior?.payload.required_follow_up) });
  const [materiality, setMateriality] = useState(String(prior?.payload.materiality ?? "unknown"));
  const [rationale, setRationale] = useState(String(prior?.payload.rationale ?? ""));
  return <details className="panel stack"><summary>{prior ? "Reviewed" : "Unreviewed"} · {entry.claim}</summary>
    <div className="row"><span className="badge">Frozen revision {entry.revision}</span><span className="badge">Recorded priority: {entry.tier ?? "unknown"}</span>{entry.sample_inputs && <span className="badge warn">Sample data</span>}<span className="small muted">{dt(entry.available_at)}</span></div>
    <Link to={`/intel/insights/${encodeURIComponent(entry.finding_id)}`}>Open finding</Link>
    <form className="stack" onSubmit={event => { event.preventDefault(); onSave({ story_id: entry.story_id, previous_id: prior?.id ?? null,
      ...Object.fromEntries(dimensions.map(([dim]) => [dim, bool(values[dim])])), materiality: materiality === "unknown" ? null : Number(materiality), rationale, idempotency_key: key() }); }}>
      <div className="cols-2">{dimensions.map(([dim, title]) => <label key={dim}>{title}<SelectField value={values[dim]} disabled={disabled} onValueChange={v => setValues(old => ({ ...old, [dim]: v as Tri }))}>
        <SelectOption value="unknown">Unknown / not assessed</SelectOption><SelectOption value="yes">Yes</SelectOption><SelectOption value="no">No</SelectOption>
      </SelectField></label>)}</div>
      <label>Materiality to fund research<SelectField value={materiality} disabled={disabled} onValueChange={setMateriality}><SelectOption value="unknown">Unknown / not assessed</SelectOption>{["0 · Immaterial", "1 · Minor", "2 · Material", "3 · Critical"].map((label, i) => <SelectOption key={i} value={String(i)}>{label}</SelectOption>)}</SelectField></label>
      <label>Human rationale<textarea value={rationale} disabled={disabled} onChange={e => setRationale(e.target.value)} minLength={10} maxLength={3000} required /></label>
      {prior && <p className="small muted">Last labelled by {prior.evaluator_id} · {dt(prior.recorded_at)}. Saving retains the earlier revision.</p>}
      <button className="primary" disabled={disabled}>{prior ? "Save label revision" : "Save human labels"}</button>
    </form>
  </details>;
}

function MissEditor({ value, disabled, save }: { value?: Label; disabled: boolean; save: (body: Record<string, unknown>) => void }) {
  const [evidence, setEvidence] = useState<string[]>(value ? [value.subject_key] : []);
  const [rationale, setRationale] = useState(String(value?.payload.rationale ?? ""));
  const [missed, setMissed] = useState(value?.payload.missed_development !== false);
  return <form className="stack" onSubmit={event => { event.preventDefault(); if (evidence.length === 1) save({ evidence_id: evidence[0], previous_id: value?.id ?? null, missed_development: missed, rationale, idempotency_key: key() }); }}>
    <p className="small muted">A reported miss needs a shared source dated in the observation window. These reports have no exhaustive denominator and do not establish recall.</p>
    {!value && <EvidenceSelection value={evidence} onChange={ids => setEvidence(ids.slice(-1))} disabled={disabled} />}
    <label><input type="checkbox" checked={missed} disabled={disabled} onChange={e => setMissed(e.target.checked)} />This development was missed</label>
    <label>Miss or correction rationale<textarea required minLength={20} maxLength={3000} value={rationale} disabled={disabled} onChange={e => setRationale(e.target.value)} /></label>
    <button disabled={disabled || evidence.length !== 1}>{value ? "Save miss revision" : "Record cited miss"}</button>
  </form>;
}

function Review({ detail, disabled, busy, act, reload }: { detail: Detail; disabled: boolean; busy: boolean; act: Act; reload: () => void }) {
  const { me } = useApp();
  const [lockConsent, setLockConsent] = useState(false);
  const { protocol, cohort, result, labels } = detail;
  const endpoint = `/system/quality/research/${encodeURIComponent(protocol.id)}`;
  const editable = !disabled && !result && protocol.evaluator_id === me?.user_id;
  const latest = new Map<string, Label>(); labels.forEach(label => latest.set(`${label.kind}:${label.subject_key}`, label));
  const ordered = cohort?.inputs.ranking.map(story => cohort.inputs.universe.find(entry => entry.story_id === story)!).filter(Boolean) ?? [];
  return <Section title={protocol.settings.title}>
    <div className="row"><span className="badge">{protocol.visibility}</span><span className="badge">{protocol.settings.mode}</span><span className="badge">{protocol.settings.split}</span>{protocol.settings.include_samples && <span className="badge warn">Sample research allowed · demonstration results</span>}{result && <span className="badge">Finalized · labels locked</span>}</div>
    <p className="small">Observation window: {dt(protocol.settings.window_start)} to {dt(protocol.settings.window_end)} (end excluded). Evaluator: {protocol.evaluator_id}.</p>
    <p className="small muted">{protocol.settings.rationale}</p>
    <details><summary>Frozen protocol and rubric</summary><dl>{Object.entries(protocol.settings.rubric).map(([term, value]) => <div key={term}><dt>{term.replaceAll("_", " ")}</dt><dd>{value}</dd></div>)}</dl><p className="small mono">Protocol hash: {protocol.protocol_hash}</p><p className="small">Directory scope: {protocol.settings.entity_ids.join(", ")}. Types: {protocol.settings.insight_types.join(", ") || "All configured finding types"}.</p></details>
    {!cohort ? <div className="stack"><p>The eligible universe can be frozen after the registered window ends. No labels or ranking metrics exist yet.</p>
      <button className="primary" disabled={disabled || busy || protocol.owner_id !== me?.user_id || new Date(protocol.settings.window_end) > new Date()} onClick={() => void act(() => api.post(`${endpoint}/freeze`), reload)}>Freeze eligible universe</button></div> : <>
      <Section title="Coverage"><p>{ordered.length} unique eligible stories · {cohort.inputs.universe.filter(entry => latest.has(`finding:${entry.story_id}`)).length} reviewed stories</p><p className="small muted">{cohort.inputs.coverage}</p>
        <details><summary>Excluded records and stories</summary><p className="small muted">Sample and unavailable-source counts refer to unique stories. Unavailable-representation and outside-scope/window counts refer to finding records; these counts have different denominators.</p><dl>{Object.entries(cohort.inputs.exclusions).map(([name, count]) => <div key={name}><dt>{name.replaceAll("_", " ")}</dt><dd>{num(count)}</dd></div>)}</dl></details>
      </Section>
      {result && <Section title="Research usefulness results"><p className="permission-notice">{result.inputs.metrics.sample_inputs ? "Sample demonstration · " : ""}{protocol.settings.mode === "retrospective" ? "Retrospective descriptive review" : "Prospectively registered research review"}. Predictive skill and investment alpha were not evaluated.</p>
        <TableRegion label="Research evaluation labels table"><table><thead><tr><th>Measure</th><th>Recorded priority</th><th>Recency baseline</th></tr></thead><tbody>
          <tr><td>Precision at {protocol.settings.top_k}</td><td>{result.inputs.metrics.precision_at_k == null ? "Unavailable · incomplete relevance labels" : pct(result.inputs.metrics.precision_at_k)}</td><td>{result.inputs.metrics.recency_precision_at_k == null ? "Unavailable" : pct(result.inputs.metrics.recency_precision_at_k)}</td></tr>
          <tr><td>nDCG at {protocol.settings.top_k}</td><td>{result.inputs.metrics.ndcg_at_k == null ? "Unavailable · incomplete or no positive materiality labels" : num(result.inputs.metrics.ndcg_at_k, 4)}</td><td>{result.inputs.metrics.recency_ndcg_at_k == null ? "Unavailable" : num(result.inputs.metrics.recency_ndcg_at_k, 4)}</td></tr>
          {[["novelty_rate", "Novel findings"], ["duplication_rate", "Duplicate findings"], ["required_follow_up_rate", "Follow-up required"]].map(([metric, label]) => <tr key={metric}><td>{label}</td><td colSpan={2}>{result.inputs.metrics[metric] == null ? "Unavailable · incomplete labels" : pct(result.inputs.metrics[metric])}</td></tr>)}
          <tr><td>Reported missed developments</td><td colSpan={2}>{num(result.inputs.metrics.reported_missed_developments)} · exhaustive recall unavailable</td></tr>
        </tbody></table></TableRegion>
        <ul className="small muted">{result.inputs.qualifications.map(text => <li key={text}>{text}</li>)}</ul>
        <details><summary>Retained evaluation details</summary><pre>{JSON.stringify({ metrics: result.inputs.metrics, eval_run_id: result.eval_run_id, content_hash: result.content_hash }, null, 2)}</pre></details>
      </Section>}
      <Section title="Human labels"><p className="small muted">Unknown is preserved. Ranking metrics require complete labels for their dimension across the frozen universe. Labels follow the protocol’s {protocol.visibility} visibility.</p>
        {!ordered.length && <Empty>No eligible stories. An empty cohort cannot establish ranking performance.</Empty>}
        {ordered.map(entry => { const prior = latest.get(`finding:${entry.story_id}`); return <LabelEditor key={`${entry.story_id}:${prior?.id ?? "new"}`} entry={entry} prior={prior} disabled={!editable || busy} onSave={body => void act(() => api.post(`${endpoint}/labels`, body), reload)} />; })}
      </Section>
      <Section title="Reported missed developments">{[...latest.values()].filter(label => label.kind === "missed_development").map(label => <details className="panel" key={label.id}><summary>{String(label.payload.rationale)} · {label.payload.missed_development ? "Reported miss" : "Withdrawn assessment"}</summary><MissEditor value={label} disabled={!editable || busy} save={body => void act(() => api.post(`${endpoint}/misses`, body), reload)} /></details>)}
        {editable && <details><summary>Add a cited missed development</summary><MissEditor disabled={busy} save={body => void act(() => api.post(`${endpoint}/misses`, body), reload)} /></details>}
      </Section>
      {editable && <div className="panel stack"><p>Finalization calculates results once and locks this cohort and its labels. Incomplete dimensions remain unavailable. The result cannot be used to tune labels in this run.</p>
        <label><input type="checkbox" checked={lockConsent} disabled={busy} onChange={event => setLockConsent(event.target.checked)} />Finalize the current retained labels and lock this evaluation</label>
        <button className="primary" disabled={busy || !lockConsent} onClick={() => void act(() => api.post(`${endpoint}/finalize`), reload)}>Finalize research review</button></div>}
      <details><summary>Label revision history ({labels.length})</summary>{labels.map(label => <p className="small" key={label.id}>{dt(label.recorded_at)} · {label.evaluator_id} · {label.kind.replaceAll("_", " ")} · {String(label.payload.rationale)}{label.previous_id && " · revises a retained label"}</p>)}</details>
    </>}
  </Section>;
}

export function ResearchEvaluation() {
  const { asOf, readOnly, me, isOperator } = useApp();
  const [offset, setOffset] = useState(0);
  const list = useApi<{ protocols: Protocol[]; next_offset: number | null }>(`/system/quality/research?offset=${offset}`);
  const references = useApi<References>("/system/quality/research/references");
  const [selected, setSelected] = useQueryParam("research_protocol");
  const detail = useApi<Detail>(selected ? `/system/quality/research/${encodeURIComponent(selected)}` : null);
  const [busy, setBusy] = useState(false); const running = useRef(false); const [error, setError] = useState("");
  const [title, setTitle] = useState(""); const [fund, setFund] = useState(""); const [subjects, setSubjects] = useState<string[]>([]); const [subjectQuery, setSubjectQuery] = useState("");
  const [evaluator, setEvaluator] = useState(""); const [visibility, setVisibility] = useState("private"); const [mode, setMode] = useState("prospective"); const [split, setSplit] = useState("development");
  const [start, setStart] = useState(() => local(24 * 3600_000)); const [end, setEnd] = useState(() => local(8 * 24 * 3600_000));
  const [topK, setTopK] = useState(10); const [samples, setSamples] = useState(false); const [rationale, setRationale] = useState("");
  useEffect(() => { if (me?.user_id && !evaluator) setEvaluator(me.user_id); }, [me?.user_id, evaluator]);
  const disabled = readOnly || Boolean(asOf) || !["analyst", "operator", "admin"].includes(me?.role ?? "");
  const act: Act = async (fn, refresh) => { if (running.current) return; running.current = true; setBusy(true); setError(""); try { await fn(); refresh?.(); } catch (err) { setError(friendly(err)); } finally { running.current = false; setBusy(false); } };
  const refresh = () => { detail.reload(); list.reload(); };
  return <div className="stack">
    <p className="permission-notice">Research usefulness uses human review of a frozen scope. Forecast accuracy, engineering correctness and workflow savings require separate evidence.</p>
    {error && <p role="alert">{error}</p>}
    {disabled && <p className="small muted">{asOf ? "Historical evaluation views are read-only." : "Evaluation registration and labels require writable researcher access."}</p>}
    {!disabled && <details className="panel"><summary>Register a research evaluation protocol</summary>
      <form className="stack" onSubmit={event => { event.preventDefault(); void act(async () => { const saved = await api.post<Protocol>("/system/quality/research", { title, fund_id: fund, entity_ids: subjects, insight_types: [], evaluator_id: evaluator,
        visibility, mode, split, window_start: new Date(start).toISOString(), window_end: new Date(end).toISOString(), top_k: topK, include_samples: samples,
        ranking_method: "recorded_tier_then_recency_v1", rationale, idempotency_key: key() }); setSelected(saved.id); setOffset(0); }, list.reload); }}>
        <label>Evaluation title<input required minLength={5} maxLength={160} value={title} disabled={busy} onChange={e => setTitle(e.target.value)} /></label>
        <div className="cols-2"><label>Fund<SelectField required value={fund} disabled={busy} onValueChange={setFund}><SelectOption value="">Choose a fund</SelectOption>{references.data?.funds.map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label>
          <label>Visibility<SelectField value={visibility} disabled={busy} onValueChange={value => { setVisibility(value); if (value === "private") setEvaluator(me?.user_id ?? ""); }}><SelectOption value="private">Private · only my evaluation</SelectOption>{isOperator && <SelectOption value="workspace">Workspace · share cohort, labels and results</SelectOption>}</SelectField></label></div>
        <label>Human evaluator<SelectField value={evaluator} disabled={busy || visibility === "private"} onValueChange={setEvaluator}>{references.data?.evaluators.map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label>
        <fieldset disabled={busy}><legend>Directory research scope ({subjects.length} selected)</legend><input aria-label="Find Directory records for evaluation" value={subjectQuery} onChange={e => setSubjectQuery(e.target.value)} placeholder="Find Directory records" />
          <div style={{ maxHeight: 220, overflowY: "auto" }}>{references.data?.subjects.filter(item => subjects.includes(item.id) || item.name.toLowerCase().includes(subjectQuery.toLowerCase())).map(item => <label key={item.id} className="row"><input type="checkbox" checked={subjects.includes(item.id)} disabled={!subjects.includes(item.id) && subjects.length >= 100} onChange={e => setSubjects(old => e.target.checked ? [...old, item.id] : old.filter(id => id !== item.id))} />{item.name} <span className="small muted">{item.kind}</span></label>)}</div>
        </fieldset>
        <div className="cols-2"><label>Evaluation design<SelectField value={mode} disabled={busy} onValueChange={value => { setMode(value); if (value === "retrospective") setSplit("development"); }}><SelectOption value="prospective">Prospective · register before the window</SelectOption><SelectOption value="retrospective">Retrospective · descriptive review</SelectOption></SelectField></label>
          <label>Dataset split<SelectField value={split} disabled={busy} onValueChange={setSplit}><SelectOption value="development">Development</SelectOption>{mode === "prospective" && <SelectOption value="held_out">Held out · result cannot tune this run</SelectOption>}</SelectField></label>
          <label>Window starts (local time)<input type="datetime-local" required value={start} disabled={busy} onChange={e => setStart(e.target.value)} /></label><label>Window ends, exclusive (local time)<input type="datetime-local" required value={end} disabled={busy} onChange={e => setEnd(e.target.value)} /></label>
          <label>Ranking cutoff k<input type="number" required min={1} max={100} value={topK} disabled={busy} onChange={e => setTopK(Number(e.target.value))} /></label></div>
        <p className="small muted">Ranking uses recorded priority then recency, with a recency baseline. Each story appears once. The universe and rubric are immutable after registration.</p>
        <label><input type="checkbox" checked={samples} disabled={busy} onChange={e => setSamples(e.target.checked)} />Allow sample research · results will be labelled as demonstrations</label>
        <label>Protocol rationale and intended research question<textarea required minLength={20} maxLength={3000} value={rationale} disabled={busy} onChange={e => setRationale(e.target.value)} /></label>
        <button className="primary" disabled={busy || !fund || !subjects.length || !evaluator}>Register immutable protocol</button>
      </form>{references.error && <p role="alert">{references.error}</p>}
    </details>}
    {!list.data ? <Loading error={list.error} /> : <Section title="Registered evaluations"><SelectField aria-label="Choose a registered research evaluation" value={selected} onValueChange={setSelected}><SelectOption value="">Choose an evaluation</SelectOption>{selected && detail.data && !list.data.protocols.some(item => item.id === selected) && <SelectOption value={selected}>{detail.data.protocol.settings.title} · selected evaluation</SelectOption>}{list.data.protocols.map(item => <SelectOption key={item.id} value={item.id}>{item.settings.title} · {item.visibility} · {item.settings.mode}</SelectOption>)}</SelectField>
      {!list.data.protocols.length && <Empty>Human validation pending. No human research study is registered in this workspace. To evaluate usefulness with people, register a frozen scope and rubric, then collect independent human labels. AI pilot ratings are not human labels.</Empty>}
      <div className="row"><button disabled={offset === 0} onClick={() => { setSelected(""); setOffset(Math.max(0, offset - 30)); }}>Previous</button><button disabled={list.data.next_offset == null} onClick={() => { setSelected(""); setOffset(list.data!.next_offset!); }}>Next</button></div>
    </Section>}
    {selected && (!detail.data ? <Loading error={detail.error} /> : <Review key={detail.data.protocol.id} detail={detail.data} disabled={disabled} busy={busy} act={act} reload={refresh} />)}
  </div>;
}
