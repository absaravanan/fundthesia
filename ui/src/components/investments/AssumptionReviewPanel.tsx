import { Link, useSearchParams } from "react-router";
import { dt } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { SelectField, SelectOption } from "../SelectField";
import { CitationChip } from "../intel/CitationChip";
import type { MonitoringReferences } from "./monitorTypes";
import { ApprovedResearchAssignment } from "./ApprovedResearchAssignment";
import { AssumptionChecks } from "./AssumptionChecks";

export interface AssumptionReviewSummary {
  fund_id: string; fund_name: string; assumptions: number; challenged: number; material_challenges: number;
  overdue: number; unavailable_assessments: number;
}
export interface ThesisInvestmentReview {
  scope: string; knowledge_cutoff: string; funds: AssumptionReviewSummary[];
  assumptions?: {
    id: string; record_id: string; fund_id: string; fund_name: string; thesis_id: string; title: string;
    statement: string; invalidation: string; importance: string; conviction: string | null; authored_by: string; approved_by: string;
    published_at: string; review_due_at: string | null; overdue: boolean; challenged: boolean;
    material_challenge: boolean; unresolved: boolean; unavailable_assessments: boolean; sample_inputs: boolean;
    event_expectation?: { entity_id: string; event_key: string; expected_status: string; not_after: string } | null;
    expectation: { expected_range?: { lower: string; upper: string } | null; entity_id: string; metric_id: string; value: { value: string; unit: string; currency: string | null }; period: { start: string; end: string } } | null;
    assessments: { id: string; finding_id: string | null; finding_claim: string; effect: string; material_invalidation: boolean;
      rationale: string; owner_id: string; visibility: string; recorded_at: string; source_eligible: boolean;
      evidence_ids: string[]; sample_inputs: boolean }[];
  }[];
}

export function AssumptionFundFilter() {
  const [params, setParams] = useSearchParams();
  const fund = params.get("fund") ?? "";
  const setFund = (value: string) => setParams(previous => { const next = new URLSearchParams(previous); if (value) next.set("fund", value); else next.delete("fund"); next.delete("valuation_thesis_cursor"); return next; });
  const refs = useApi<MonitoringReferences>("/intel/investments/references");
  return <section className="panel stack"><label>Fund implications<SelectField value={fund} onValueChange={setFund}><SelectOption value="">All funds, shown separately</SelectOption>{refs.data?.funds.map(row => <SelectOption key={row.id} value={row.id}>{row.name}</SelectOption>)}</SelectField></label><p className="small muted">Approved assumption reviews are separate for each fund. Activity counts do not set human conviction or predict thesis validity.</p>{refs.error && <p role="alert">{refs.error}</p>}</section>;
}

export function AssumptionSummary({ review, thesisId }: { review: ThesisInvestmentReview; thesisId: string }) {
  return <div className="stack small" aria-label="Fund assumption review summary">{review.funds.map(fund => <div key={fund.fund_id} className="row"><Link to={`/intel/theses/${encodeURIComponent(thesisId)}?fund=${encodeURIComponent(fund.fund_id)}`}>{fund.fund_name}</Link><span>{fund.assumptions} approved assumptions · {fund.material_challenges} material challenges · {fund.challenged} challenged · {fund.overdue} reviews overdue</span>{fund.unavailable_assessments > 0 && <span className="badge warn">Source coverage needs review</span>}</div>)}</div>;
}

export function AssumptionReviewPanel({ review }: { review: ThesisInvestmentReview }) {
  const rows = review.assumptions ?? [];
  return <section className="panel stack" aria-label="Approved assumption reviews">
    <h2>Assumption reviews by fund</h2><p className="small muted">Material challenges appear first. These are attributable assessments of approved assumptions. Missing source coverage stays unavailable; a source count does not change conviction.</p>
    {rows.length === 0 && <p className="small muted">No approved assumptions in this fund view.</p>}
    {rows.map(row => <article key={row.id} className="card stack">
      <div className="row"><h3>{row.title}</h3>{row.material_challenge && <span className="badge warn">Material challenge</span>}{row.sample_inputs && <span className="badge warn">Sample inputs</span>}</div><p className="small muted">{row.fund_name} · Importance: {row.importance} · Analyst conviction: {row.conviction ?? "not recorded"}</p><p>{row.statement}</p><p className="small muted">Author {row.authored_by} · Approved by {row.approved_by} · Review due {dt(row.review_due_at)}{row.overdue ? " · Overdue" : ""}</p>
      <p className="small"><strong>Would be invalidated by:</strong> {row.invalidation}</p>
      {row.expectation && <p className="small">Frozen expectation: {row.expectation.metric_id} · {row.expectation.value.value} {row.expectation.value.currency ?? row.expectation.value.unit} · {row.expectation.period.start} – {row.expectation.period.end}{row.expectation.expected_range && <> · Inclusive range {row.expectation.expected_range.lower}–{row.expectation.expected_range.upper}</>}</p>}
      {row.event_expectation && <p className="small">Frozen event expectation: {row.event_expectation.event_key} · {row.event_expectation.expected_status} effective no later than {dt(row.event_expectation.not_after)}. Missing evidence remains unknown. <Link className="inline-block" to={`/intel/watch?view=conditions&fund=${encodeURIComponent(row.fund_id)}&assumption_id=${encodeURIComponent(row.id)}&new_condition=1`}>Create linked condition →</Link></p>}
      {row.expectation && <AssumptionChecks key={row.id} assumptionId={row.id} fundId={row.fund_id} />}
      {row.assessments.length === 0 && <p className="small muted">No attributable finding assessments for this approved revision.</p>}
      {row.assessments.map(assessment => <div key={assessment.id} className="stack small"><div className="row"><span className="badge">{assessment.effect}</span>{assessment.material_invalidation && <span>Human flagged material invalidation</span>}{!assessment.source_eligible && <span className="badge warn">Source or relationship revision unavailable</span>}</div><p>{assessment.rationale}</p><p className="muted">{assessment.owner_id} · {dt(assessment.recorded_at)} · {assessment.visibility}</p>{assessment.finding_id && <Link to={`/intel/insight/${encodeURIComponent(assessment.finding_id)}?fund=${encodeURIComponent(row.fund_id)}`}>{assessment.finding_claim}</Link>}<div className="row">{assessment.evidence_ids.map(id => <CitationChip key={id} ev={id} />)}</div></div>)}
      <ApprovedResearchAssignment identifier={row.id} />
      <div className="row"><a href="#structured-assumptions">Review or revise assumption ↓</a><Link to={`/intel/book?fund=${encodeURIComponent(row.fund_id)}&view=reviews`}>Assigned follow-ups →</Link></div>
    </article>)}
  </section>;
}
