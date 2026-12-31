import { useRef, useState } from "react";
import { Link } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { dt } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { SelectField, SelectOption } from "../SelectField";
import { CitationChip } from "../intel/CitationChip";
import { Loading } from "../ui";
import { FindingExpectationComparison } from "./FindingExpectationComparison";
import { FundAssessmentEditor, RelationshipEditor } from "./FundResearchEditors";
import { NewReviewItem } from "./ResearchReviewQueue";
import type { MonitoringReferences } from "./monitorTypes";
import type { EconomicRelationship, FundAssessment, FundRelevance, RelevanceSummary } from "./relevanceTypes";
import { financialPercent } from "./types";

export function RelevanceExcerpt({ result, findingId, showLink = true }: { result: RelevanceSummary; findingId: string; showLink?: boolean }) {
  return <section className="stack small" aria-label="Fund relevance">
    <div className="row"><span className="badge">Fund review: {result.review_priority}</span><span>{result.fund_name}</span>{result.sample_inputs && <span className="badge warn">Sample inputs</span>}</div>
    <p>{result.reason}</p>
    {result.exposures.slice(0, 3).map(exposure => <p key={exposure.instrument_id} className="muted">{exposure.instrument_name} · {exposure.holding_status.replaceAll("_", " ")} · {financialPercent(exposure.weight, 2)} · Qualitative direction: {exposure.fund_direction}</p>)}
    {result.affected_assumptions.slice(0, 2).map(assumption => <p key={assumption.assessment_id}>Assumption: {assumption.title} · {assumption.effect}{!assumption.current_revision ? " · Prior approved revision" : ""}</p>)}
    {showLink && <Link to={`/intel/insight/${encodeURIComponent(findingId)}?fund=${encodeURIComponent(result.fund_id)}`}>Review fund implication →</Link>}
  </section>;
}

export function FundRelevancePanel({ findingId, entities, claim }: { findingId: string; entities: string[]; claim: string }) {
  const { configuration } = useApp();
  if (!configuration?.navigation.some(view => view.capability === "portfolio")) return null;
  return <RelevanceWorkspace key={findingId} findingId={findingId} entities={entities} claim={claim} />;
}

function RelevanceWorkspace({ findingId, entities, claim }: { findingId: string; entities: string[]; claim: string }) {
  const { me, readOnly, asOf, isOperator, toast } = useApp();
  const [fund, setFund] = useQueryParam("fund");
  const [personal, setPersonal] = useState(false);
  const refs = useApi<MonitoringReferences>("/intel/investments/references");
  const relevance = useApi<FundRelevance>(fund ? `/intel/investments/fund-relevance?fund_id=${encodeURIComponent(fund)}&finding_id=${encodeURIComponent(findingId)}&include_private=${personal}` : null);
  const assessments = useApi<FundAssessment[]>(fund ? `/intel/investments/fund-assessments?fund_id=${encodeURIComponent(fund)}&finding_id=${encodeURIComponent(findingId)}` : null);
  const relationships = useApi<EconomicRelationship[]>("/intel/investments/relationships?limit=500");
  const [editor, setEditor] = useState<FundAssessment | "new" | null>(null);
  const [relationshipEditor, setRelationshipEditor] = useState<EconomicRelationship | "new" | null>(null);
  const [assign, setAssign] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const key = useRef(crypto.randomUUID());
  const canWrite = !readOnly && !asOf && ["analyst", "operator", "admin"].includes(me?.role ?? "");
  const result = relevance.data;
  const modelOwned = Boolean(result?.rule_version.startsWith("llm-fund-relevance/"));
  async function generateModelAssessment() {
    if (lock.current || !result?.snapshot_id || !canWrite || personal || !isOperator) return;
    lock.current = true; setBusy(true); setError("");
    try {
      const answer = await api.post<FundRelevance>("/intel/portfolio/research/generate", { fund_id: fund, finding_id: findingId, snapshot_id: result.snapshot_id });
      if (answer.assessment_status === "pending") setError(answer.reason);
      refresh();
    } catch (e) { setError(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  function refresh() { relevance.reload(); assessments.reload(); relationships.reload(); }
  async function freeze(shared: boolean) {
    if (lock.current || !result?.snapshot_id || !canWrite) return;
    lock.current = true; setBusy(true); setError("");
    try { await api.post("/intel/investments/fund-relevance/freeze", { fund_id: fund, finding_id: findingId, snapshot_id: result.snapshot_id, visibility: shared ? "workspace" : "private", include_private: personal, expected_input_hash: result.input_hash, idempotency_key: key.current }); key.current = crypto.randomUUID(); toast("Relevance snapshot preserved", "ok"); }
    catch (e) { setError(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  const replaced = new Set(assessments.data?.map(row => row.previous_id));
  const current = assessments.data?.filter(row => !row.superseded && !replaced.has(row.id));
  const replacedRelations = new Set(relationships.data?.filter(row => new Date(row.valid_from).getTime() <= new Date(asOf ?? Date.now()).getTime()).map(row => row.previous_id));
  const namedRelations = relationships.data?.filter(row => entities.includes(row.subject_id) && !row.superseded && !replacedRelations.has(row.id));
  return <section className="panel stack" aria-label="Relevance to this fund">
    <h2>Relevance to this fund</h2>
    <label>Fund<SelectField value={fund} onValueChange={value => { setFund(value); setEditor(null); setAssign(false); key.current = crypto.randomUUID(); }}><SelectOption value="">Choose a fund</SelectOption>{refs.data?.funds.map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label>
    {refs.error && <p role="alert">{refs.error}</p>}
    {fund && <FindingExpectationComparison key={`${findingId}:${fund}:${asOf}:${me?.user_id}:${me?.workspace_id}`} findingId={findingId} fundId={fund} />}
    {fund ? <><label className="small"><input type="checkbox" checked={personal} onChange={e => { setPersonal(e.target.checked); key.current = crypto.randomUUID(); }} />Include my private assessments and relationships</label>
      {personal && <p className="small muted">Private analysis includes only the personal inputs accessible to you. It cannot be saved as shared research.</p>}
      {!result ? <Loading error={relevance.error} /> : <><RelevanceExcerpt result={result} findingId={findingId} showLink={false} />{result.private_sources_unavailable && <p className="banner small">Some private economic research is unavailable under current source access. Relevance coverage is incomplete.</p>}
      <p className="small muted">Holdings effective {dt(result.snapshot_effective_at)} · Knowledge cutoff {dt(result.knowledge_cutoff)} · Evidence status remains {result.finding?.status ?? "the finding’s recorded status"}.</p>
      {modelOwned && <><p className="small">{result.assessment_status === "pending" ? "Model assessment pending; no rule-based relevance verdict is substituted." : "Model assessment retained for this evidence and holdings snapshot."}</p>{result.next_action && <p><strong>Next action:</strong> {result.next_action}</p>}{result.assessment_status === "pending" && isOperator && !personal && <button disabled={!canWrite || busy || !result.snapshot_id} onClick={generateModelAssessment}>{busy ? "Investigating…" : "Assess with model"}</button>}</>}
      <div className="row"><button disabled={!canWrite} onClick={() => setEditor("new")}>Assess implication</button><button disabled={!canWrite} onClick={() => setAssign(true)}>Assign follow-up</button><Link to={`/intel/book?fund=${encodeURIComponent(fund)}&view=decisions`}>Record decision →</Link><button disabled={!canWrite || busy || !result.snapshot_id} onClick={() => freeze(false)}>Preserve private analysis</button>{isOperator && !personal && <button disabled={!canWrite || busy || !result.snapshot_id} onClick={() => freeze(true)}>Preserve shared analysis</button>}</div>
      {result.affected_assumptions.map(assumption => <article key={assumption.assessment_id} className="card small"><strong>{assumption.title}</strong><p>{assumption.effect} · {assumption.rationale}</p>{assumption.thesis_id && <Link to={`/intel/theses/${encodeURIComponent(assumption.thesis_id)}`}>Review assumption →</Link>}</article>)}
      <details><summary>Exposure mechanisms and decision details</summary><div className="stack">{result.exposures.map(exposure => <article key={exposure.instrument_id} className="card small"><h4>{exposure.instrument_name}</h4>{exposure.reasons.map(reason => <p key={reason}>{reason}</p>)}{exposure.mechanisms.map((mechanism, index) => <div key={mechanism.relationship_id ?? index}><p>{mechanism.driver && <strong>{mechanism.driver}: </strong>}{mechanism.mechanism}</p>{!modelOwned && <p>{mechanism.channel} channel · {mechanism.horizon_months} months · Driver increase effect: {mechanism.direction}{!mechanism.source_eligible ? " · Source unavailable" : ""}</p>}{mechanism.evidence_ids.map(id => <CitationChip key={id} ev={id} />)}</div>)}</article>)}{!modelOwned && <><p>Rules: {result.rule_version}. Material weight {financialPercent(result.policy.material_weight, 2)}; significant expectation change {financialPercent(result.policy.significant_relative_change, 2)}; catalyst review horizon {result.policy.urgent_days} days.</p><p>{result.policy.rationale}</p></>}{modelOwned && <div className="row">{result.evidence_ids.map(id => <CitationChip key={id} ev={id} />)}</div>}{result.rule_contributions.map((fact, index) => <p key={index}>{fact.priority} · {fact.rule.replaceAll("_", " ")} · {fact.reason}</p>)}{result.limitations.map(text => <p key={text} className="muted">{text}</p>)}</div></details>
      </>}
      {editor && canWrite && <FundAssessmentEditor key={editor === "new" ? "new" : editor.id} initial={editor === "new" ? undefined : editor} fundId={fund} findingId={findingId} entities={entities} onClose={() => setEditor(null)} onSaved={() => { setEditor(null); refresh(); }} />}
      {assign && canWrite && <NewReviewItem key={fund} fundId={fund} source={{ findingId, title: `Review: ${claim}`.slice(0, 200), description: `Review the evidence and fund implication of this development: ${claim}`.slice(0, 10000), priority: result && ["critical", "high", "medium", "low"].includes(result.review_priority) ? result.review_priority : "medium" }} onClose={() => setAssign(false)} onSaved={() => { setAssign(false); toast("Research follow-up assigned", "ok"); }} />}
      <details><summary>Attributable assessments and revisions</summary>{assessments.error && <p role="alert">{assessments.error}</p>}{current?.map(row => <article key={row.id} className="card small"><span className="badge">{row.visibility}</span><p>{row.assessment.rationale}</p><p>{row.assessment.effect} · {dt(row.recorded_at)} · {row.owner_id}</p><button disabled={!canWrite || (row.visibility === "workspace" ? !isOperator : row.owner_id !== me?.user_id)} onClick={() => setEditor(row)}>Revise assessment</button><details><summary>Earlier revisions</summary>{assessments.data?.filter(item => item.record_id === row.record_id && item.id !== row.id).map(item => <p key={item.id}>{dt(item.recorded_at)} · {item.assessment.rationale}</p>)}</details></article>)}</details>
    </> : <p className="small muted">Select a fund to inspect its accepted holdings, economic connections, and review priorities.</p>}
    <details><summary>Economic relationships for named subjects</summary>{relationships.error && <p role="alert">{relationships.error}</p>}<button disabled={!canWrite} onClick={() => setRelationshipEditor("new")}>Add economic relationship</button>{namedRelations?.map(row => <article key={row.id} className="card small"><strong>{row.subject_name} → {row.instrument_name}</strong><p>{row.definition.mechanism}</p><p>{row.visibility} · Valid {dt(row.valid_from)}{row.valid_to ? ` – ${dt(row.valid_to)}` : " onward"}</p><button disabled={!canWrite || (row.visibility === "workspace" ? !isOperator : row.owner_id !== me?.user_id)} onClick={() => setRelationshipEditor(row)}>Revise relationship</button></article>)}</details>
    {relationshipEditor && canWrite && <RelationshipEditor key={relationshipEditor === "new" ? "new" : relationshipEditor.id} initial={relationshipEditor === "new" ? undefined : relationshipEditor} entities={entities} onClose={() => setRelationshipEditor(null)} onSaved={() => { setRelationshipEditor(null); refresh(); }} />}
    {error && <p role="alert" className="error-box">{error}</p>}
  </section>;
}
