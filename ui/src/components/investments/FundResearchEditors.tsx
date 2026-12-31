import { useRef, useState } from "react";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
import { SelectField, SelectOption } from "../SelectField";
import { Loading } from "../ui";
import { EvidenceSelection } from "./EvidenceSelection";
import type { MonitoringReferences } from "./monitorTypes";
import type { EconomicRelationship, FundAssessment } from "./relevanceTypes";
import type { PublishedReview } from "./reviewTypes";

const DIRECTIONS = ["positive", "negative", "neutral", "mixed", "unknown"];
function localTime(value: string) { const date = new Date(value); return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16); }
function Choice({ label, value, values, onChange }: { label: string; value: string; values: string[]; onChange: (value: string) => void }) {
  return <label>{label}<SelectField value={value} onValueChange={onChange}>{values.map(item => <SelectOption key={item} value={item}>{item.replaceAll("_", " ")}</SelectOption>)}</SelectField></label>;
}

export function RelationshipEditor({ initial, entities, onClose, onSaved }: { initial?: EconomicRelationship; entities: string[]; onClose: () => void; onSaved: () => void }) {
  const { isOperator } = useApp();
  const refs = useApi<MonitoringReferences>("/intel/investments/references");
  const [subject, setSubject] = useState(initial?.subject_id ?? "");
  const [instrument, setInstrument] = useState(initial?.instrument_id ?? "");
  const [driver, setDriver] = useState(initial?.definition.driver ?? "");
  const [mechanism, setMechanism] = useState(initial?.definition.mechanism ?? "");
  const [channel, setChannel] = useState(initial?.definition.channel ?? "revenue");
  const [direction, setDirection] = useState(initial?.definition.direction ?? "unknown");
  const [horizon, setHorizon] = useState(initial?.definition.horizon_months ?? 12);
  const [visibility, setVisibility] = useState(initial?.visibility ?? "private");
  const [from, setFrom] = useState(localTime(initial?.valid_from ?? new Date().toISOString()));
  const [until, setUntil] = useState(initial?.valid_to ? localTime(initial.valid_to) : "");
  const [evidence, setEvidence] = useState(initial?.evidence_ids ?? []);
  const [numeric, setNumeric] = useState(!!initial?.definition.sensitivity);
  const [low, setLow] = useState(initial?.definition.sensitivity?.low ?? "");
  const [high, setHigh] = useState(initial?.definition.sensitivity?.high ?? "");
  const [numerator, setNumerator] = useState(initial?.definition.sensitivity?.numerator_unit ?? "fraction");
  const [denominator, setDenominator] = useState(initial?.definition.sensitivity?.denominator_unit ?? "fraction");
  const [method, setMethod] = useState(initial?.definition.sensitivity?.method ?? "");
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false), key = useRef(crypto.randomUUID());
  async function submit() {
    if (lock.current) return;
    lock.current = true; setBusy(true); setFailure("");
    try { await api.post("/intel/investments/relationships", { subject_id: subject, instrument_id: instrument, driver, mechanism, channel, direction, horizon_months: horizon,
      valid_from: new Date(from).toISOString(), valid_to: until ? new Date(until).toISOString() : null, evidence_ids: evidence, visibility,
      sensitivity: numeric ? { low, high, numerator_unit: numerator, denominator_unit: denominator, method } : null,
      previous_id: initial?.id ?? null, idempotency_key: key.current }); onSaved(); }
    catch (e) { setFailure(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  if (!refs.data) return <Loading error={refs.error} />;
  return <form className="panel stack" onSubmit={e => { e.preventDefault(); submit(); }}><h3>{initial ? "Revise economic relationship" : "Add economic relationship"}</h3><fieldset className="stack border-0 p-0 m-0 min-w-0" disabled={busy}>
    <p className="small muted">Describe a sourced economic mechanism. The direction states the effect of an increase in the named driver on the affected instrument’s economics. It is separate from a share-price prediction.</p>
    <label>Driver subject<SelectField value={subject} disabled={!!initial} onValueChange={setSubject}><SelectOption value="">Choose named subject</SelectOption>{refs.data.subjects.filter(item => entities.includes(item.id)).map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label>
    <label>Affected instrument<SelectField value={instrument} disabled={!!initial} onValueChange={setInstrument}><SelectOption value="">Choose instrument</SelectOption>{refs.data.subjects.filter(item => item.kind === "instrument" && item.id !== subject).map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label>
    <label>Driver<input required minLength={3} maxLength={300} value={driver} onChange={e => setDriver(e.target.value)} /></label><label>Economic mechanism<textarea required minLength={20} maxLength={5000} value={mechanism} onChange={e => setMechanism(e.target.value)} /></label>
    <Choice label="Economic channel" value={channel} values={["revenue", "cost", "capital"]} onChange={setChannel} /><Choice label="Effect of a driver increase" value={direction} values={DIRECTIONS} onChange={setDirection} />
    <label>Time horizon (months)<input required type="number" min={1} max={120} value={horizon} onChange={e => setHorizon(Number(e.target.value))} /></label>
    <div className="row"><label>Valid from<input required type="datetime-local" value={from} onChange={e => setFrom(e.target.value)} /></label><label>Valid until (optional)<input type="datetime-local" value={until} onChange={e => setUntil(e.target.value)} /></label></div>
    <label><input type="checkbox" checked={numeric} onChange={e => setNumeric(e.target.checked)} />Include a sourced sensitivity range</label>
    {numeric && <section className="card stack"><p className="small muted">A coefficient needs explicit units and a method. This range is preserved for review; the relevance rules do not turn it into a return forecast. Monetary models require a currency-aware provider adapter.</p><div className="row"><label>Low<input required value={low} onChange={e => setLow(e.target.value)} /></label><label>High<input required value={high} onChange={e => setHigh(e.target.value)} /></label></div><Choice label="Numerator unit" value={numerator} values={["fraction", "percentage_points", "count", "multiple", "shares"]} onChange={setNumerator} /><Choice label="Denominator unit" value={denominator} values={["fraction", "percentage_points", "count", "multiple", "shares"]} onChange={setDenominator} /><label>Method and estimation basis<textarea required minLength={10} maxLength={2000} value={method} onChange={e => setMethod(e.target.value)} /></label></section>}
    <label>Audience<SelectField value={visibility} disabled={!!initial} onValueChange={value => setVisibility(value as "private" | "workspace")}><SelectOption value="private">Private</SelectOption>{isOperator && <SelectOption value="workspace">Workspace</SelectOption>}</SelectField></label>{visibility === "workspace" && <p className="small muted">The mechanism and selected shared source quotations will be visible to workspace members.</p>}
    <EvidenceSelection value={evidence} onChange={setEvidence} disabled={busy} />{failure && <p className="error-box" role="alert">{failure}</p>}
    <div className="row"><button disabled={busy || !subject || !instrument || !evidence.length}>{busy ? "Saving…" : "Save relationship revision"}</button><button type="button" disabled={busy} onClick={onClose}>Cancel</button></div>
  </fieldset></form>;
}

export function FundAssessmentEditor({ initial, fundId, findingId, entities, onClose, onSaved }: { initial?: FundAssessment; fundId: string; findingId: string; entities: string[]; onClose: () => void; onSaved: () => void }) {
  const { isOperator } = useApp();
  const refs = useApi<MonitoringReferences>("/intel/investments/references");
  const relationships = useApi<EconomicRelationship[]>("/intel/investments/relationships?limit=500");
  const assumptions = useApi<PublishedReview[]>(`/intel/investments/published-reviews?kind=assumption&fund_id=${encodeURIComponent(fundId)}`);
  const comparisons = useApi<{ id: string; compatible: boolean; is_prior_expectation: boolean; actual: string | null; expected: string | null; relative_delta: string | null }[]>(`/intel/investments/comparisons?fund_id=${encodeURIComponent(fundId)}`);
  const [instrument, setInstrument] = useState(initial?.instrument_id ?? "");
  const [relationship, setRelationship] = useState(initial?.relationship_id ?? "");
  const [assumption, setAssumption] = useState(initial?.published_assumption_id ?? "");
  const [comparison, setComparison] = useState(initial?.comparison_id ?? "");
  const [direction, setDirection] = useState(initial?.assessment.input_direction ?? "unknown");
  const [effect, setEffect] = useState(initial?.assessment.effect ?? "unresolved");
  const [invalidation, setInvalidation] = useState(initial?.assessment.material_invalidation ?? false);
  const [catalyst, setCatalyst] = useState(initial?.assessment.catalyst_due_at ? localTime(initial.assessment.catalyst_due_at) : "");
  const [novelty, setNovelty] = useState(initial?.assessment.novelty ?? "unknown");
  const [feedback, setFeedback] = useState(initial?.assessment.feedback ?? "normal");
  const [rationale, setRationale] = useState(initial?.assessment.rationale ?? "");
  const [evidence, setEvidence] = useState(initial?.evidence_ids ?? []);
  const [visibility, setVisibility] = useState(initial?.visibility ?? "private");
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false), key = useRef(crypto.randomUUID());
  const replaced = new Set(relationships.data?.filter(row => new Date(row.valid_from).getTime() <= Date.now()).map(row => row.previous_id));
  const available = relationships.data?.filter(row => !row.superseded && !replaced.has(row.id) && row.instrument_id === instrument && entities.includes(row.subject_id) && (visibility === "private" || row.visibility === "workspace") && new Date(row.valid_from).getTime() <= Date.now() && (!row.valid_to || new Date(row.valid_to).getTime() > Date.now()));
  const published = new Set<string>();
  const currentAssumptions = assumptions.data?.filter(row => { if (published.has(row.record_id)) return false; published.add(row.record_id); return true; });
  async function submit() {
    if (lock.current) return;
    lock.current = true; setBusy(true); setFailure("");
    try { await api.post("/intel/investments/fund-assessments", { fund_id: fundId, finding_id: findingId, instrument_id: instrument,
      relationship_id: relationship || null, published_assumption_id: assumption || null, comparison_id: visibility === "private" ? comparison || null : null,
      input_direction: direction, effect, material_invalidation: invalidation, catalyst_due_at: catalyst ? new Date(catalyst).toISOString() : null,
      novelty, feedback, rationale, evidence_ids: evidence, visibility, previous_id: initial?.id ?? null, idempotency_key: key.current }); onSaved(); }
    catch (e) { setFailure(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  if (!refs.data || !relationships.data || !assumptions.data || !comparisons.data) return <Loading error={refs.error ?? relationships.error ?? assumptions.error ?? comparisons.error} />;
  return <form className="panel stack" onSubmit={e => { e.preventDefault(); submit(); }}><h3>{initial ? "Revise fund assessment" : "Assess fund implication"}</h3><fieldset className="stack border-0 p-0 m-0 min-w-0" disabled={busy}>
    <p className="small muted">Record an attributable research judgment. This assessment affects review priority for the chosen fund and leaves the canonical finding’s evidence status intact.</p>
    <label>Affected instrument<SelectField value={instrument} disabled={!!initial} onValueChange={value => { setInstrument(value); setRelationship(""); setComparison(""); }}><SelectOption value="">Choose instrument</SelectOption>{refs.data.subjects.filter(item => item.kind === "instrument").map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label>
    <label>Economic relationship<SelectField value={relationship} onValueChange={setRelationship}><SelectOption value="">Direct named instrument or declared exposure path</SelectOption>{available?.map(row => <SelectOption key={row.id} value={row.id}>{row.subject_name} → {row.instrument_name} · {row.definition.driver}</SelectOption>)}</SelectField></label>
    <Choice label={relationship ? "Observed change in the named driver" : "Economic effect on the directly named instrument"} value={direction} values={DIRECTIONS} onChange={setDirection} />
    <p className="small muted">An indirect effect requires a current economic relationship from a named subject. Unknown direction stays unknown. This is a qualitative economic interpretation, not a predictive probability.</p>
    <label>Approved assumption (optional)<SelectField value={assumption} onValueChange={value => { setAssumption(value); if (!value) setInvalidation(false); }}><SelectOption value="">No linked approved assumption</SelectOption>{currentAssumptions?.map(row => <SelectOption key={row.id} value={row.id}>{row.payload.title}</SelectOption>)}</SelectField></label>
    <Choice label="Evidence implication" value={effect} values={["supporting", "challenging", "neutral", "unresolved"]} onChange={value => { setEffect(value); if (value !== "challenging") setInvalidation(false); if (value === "neutral") setDirection("neutral"); }} />
    <label><input type="checkbox" disabled={!assumption || effect !== "challenging"} checked={invalidation} onChange={e => setInvalidation(e.target.checked)} />Material invalidation of the linked assumption</label>
    <label>Unresolved catalyst review deadline (optional)<input type="datetime-local" value={catalyst} onChange={e => setCatalyst(e.target.value)} /></label>
    <Choice label="Novelty assessment" value={novelty} values={["new", "repeated", "unknown"]} onChange={setNovelty} /><Choice label="Review request" value={feedback} values={["normal", "raise_review"]} onChange={setFeedback} />
    <label>Rationale<textarea required minLength={20} maxLength={10000} value={rationale} onChange={e => setRationale(e.target.value)} /></label>
    <label>Audience<SelectField value={visibility} disabled={!!initial} onValueChange={value => { setVisibility(value as "private" | "workspace"); setComparison(""); setRelationship(""); }}><SelectOption value="private">Private</SelectOption>{isOperator && <SelectOption value="workspace">Workspace</SelectOption>}</SelectField></label>
    {visibility === "private" ? <label>Compatible prior expectation comparison (optional)<SelectField value={comparison} onValueChange={setComparison}><SelectOption value="">No linked comparison</SelectOption>{comparisons.data.filter(row => row.compatible && row.is_prior_expectation).map(row => <SelectOption key={row.id} value={row.id}>Actual {row.actual} vs expected {row.expected} · Relative delta {row.relative_delta ?? "undefined"}</SelectOption>)}</SelectField><span className="small muted">The backend checks that the comparison belongs to this fund and instrument. Private comparisons stay private.</span></label> : <p className="small muted">This assessment, rationale, and selected shared evidence will be visible to workspace members. Private expectation comparisons are excluded.</p>}
    <EvidenceSelection value={evidence} onChange={setEvidence} disabled={busy} />{failure && <p role="alert" className="error-box">{failure}</p>}
    <div className="row"><button disabled={busy || !instrument || !evidence.length}>{busy ? "Saving…" : "Save assessment revision"}</button><button type="button" disabled={busy} onClick={onClose}>Cancel</button></div>
  </fieldset></form>;
}
