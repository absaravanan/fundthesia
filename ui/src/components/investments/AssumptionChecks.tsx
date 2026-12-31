import { useRef, useState } from "react";
import { Link } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { dt } from "../../format";
import { useApi } from "../../hooks";
import { CitationChip } from "../intel/CitationChip";
import { Loading } from "../ui";
import type { InvestmentPage, ReviewItem } from "./monitorTypes";

interface ObservationCheck {
  id: string; fund_id: string; published_assumption_id: string; knowledge_cutoff: string; recorded_at: string;
  visibility: string; owner_id: string; thesis_id: string | null; assumption_current: boolean; newer_inputs_recorded: boolean; review_item: ReviewItem | null;
  result: {
    assumption_title: string; expected: { value: string; unit: string; currency: string | null };
    metric: { metric_id: string; period: { start: string; end: string }; accounting_basis: string; consolidation_scope: string; source_kind: string };
    expected_range?: { lower: string; upper: string } | null; range_position?: string | null;
    actual: string | null; absolute_delta: string | null; relative_delta: string | null;
    proposed_effect: string; status: string; reason: string; explanation: string; is_prior_expectation: boolean | null;
    sample_inputs: boolean; evidence_ids: string[]; observation_ids: string[]; limitations: string[];
    max_source_age_days: number; conviction_unchanged: boolean;
  };
}

export function ObservationCheckResult({ row, showReviewLink = true }: { row: ObservationCheck; showReviewLink?: boolean }) {
  const result = row.result;
  return <article className="card stack small"><div className="row"><span className="badge">{row.visibility === "private" ? "Private check" : "Shared check"}</span><span className="badge">{result.status === "unknown" ? "Unknown coverage" : `Proposed financial implication: ${result.proposed_effect}`}</span>{result.sample_inputs && <span className="badge warn">Sample inputs</span>}{!row.assumption_current && <span className="badge warn">Prior approved assumption revision</span>}</div>
    <p><strong>{result.assumption_title}</strong></p><p>{result.explanation}</p>
    {row.newer_inputs_recorded && <p className="badge warn">Newer recorded observations exist. Run a fresh check before using this proposal.</p>}
    {result.actual !== null && <p>Actual {result.actual} vs expected {result.expected.value} {result.expected.currency ?? result.expected.unit} · Absolute delta {result.absolute_delta} · Relative delta {result.relative_delta ?? "undefined for a zero expectation"}</p>}
    {result.expected_range && <p>Inclusive expected range {result.expected_range.lower}–{result.expected_range.upper} · Observation position: {result.range_position ?? "unavailable"}. Deltas use the explicit point expectation.</p>}
    <p className="muted">{result.metric.metric_id} · {result.metric.period.start} – {result.metric.period.end} · {result.metric.source_kind} · {result.metric.accounting_basis} · {result.metric.consolidation_scope}</p>
    <p className="muted">Recorded {dt(row.recorded_at)} · Knowledge cutoff {dt(row.knowledge_cutoff)} · Source freshness limit {result.max_source_age_days} days · Human conviction unchanged</p>
    <div className="row">{result.evidence_ids.map(id => <CitationChip key={id} ev={id} />)}</div>
    {row.review_item && showReviewLink && <Link to={`/intel/book?fund=${encodeURIComponent(row.fund_id)}&view=reviews&review_item_id=${encodeURIComponent(row.review_item.id)}`}>Review proposed follow-up · {row.review_item.status} →</Link>}
    <details><summary>Interpretation and limitations</summary>{result.limitations.map(text => <p key={text}>{text}</p>)}<p>{result.is_prior_expectation === null ? "Prior-expectation timing is unknown." : result.is_prior_expectation ? "The frozen expectation was recorded before the eligible source became available." : "This is a retrospective comparison, not a prior forecast check."}</p></details>
  </article>;
}

export function LinkedAssumptionCheck({ identifier }: { identifier: string }) {
  const [open, setOpen] = useState(false);
  const check = useApi<ObservationCheck>(open ? `/intel/investments/assumption-checks/${encodeURIComponent(identifier)}?include_review_history=false` : null);
  return <details onToggle={e => setOpen(e.currentTarget.open)}><summary>Frozen observation review proposal</summary>{open && (check.data ? <ObservationCheckResult row={check.data} showReviewLink={false} /> : <Loading error={check.error} />)}</details>;
}

export function AssumptionChecks({ assumptionId, fundId }: { assumptionId: string; fundId: string }) {
  const { me, asOf, readOnly } = useApp();
  return <AssumptionChecksContent key={`${assumptionId}:${fundId}:${me?.workspace_id}:${me?.user_id}:${me?.role}:${asOf ?? "live"}:${readOnly}`} assumptionId={assumptionId} fundId={fundId} />;
}

function AssumptionChecksContent({ assumptionId, fundId }: { assumptionId: string; fundId: string }) {
  const { readOnly, asOf, me, isOperator } = useApp();
  const [personal, setPersonal] = useState(false);
  const [cursor, setCursor] = useState("");
  const checks = useApi<InvestmentPage<ObservationCheck>>(`/intel/investments/assumption-checks?published_assumption_id=${encodeURIComponent(assumptionId)}&fund_id=${encodeURIComponent(fundId)}&paged=true&include_review_history=false&limit=25${personal ? "" : "&visibility=workspace"}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`);
  const [shared, setShared] = useState(false);
  const [age, setAge] = useState(120);
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false), key = useRef(crypto.randomUUID());
  const canWrite = !readOnly && !asOf && ["analyst", "operator", "admin"].includes(me?.role ?? "");
  async function evaluate() {
    if (lock.current || !canWrite) return;
    lock.current = true; setBusy(true); setFailure("");
    try { await api.post("/intel/investments/assumption-checks?include_review_history=false", { fund_id: fundId, published_assumption_id: assumptionId, visibility: shared ? "workspace" : "private", max_source_age_days: age, idempotency_key: key.current }); key.current = crypto.randomUUID(); setCursor(""); if (!shared) setPersonal(true); checks.reload(); }
    catch (e) { setFailure(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  const rows = checks.data?.items ?? [];
  return <section className="stack" aria-label="Financial observation review proposals"><h4>Observation checks</h4><p className="small muted">Compare the exact frozen expectation with eligible reported observations. A prior-expectation shortfall or overdue missing coverage proposes an assigned human review. These checks do not alter the assumption or analyst conviction.</p>
    <div className="row"><label className="small">Maximum source age (days)<input type="number" min={1} max={3650} value={age} disabled={busy || !canWrite} onChange={e => { setAge(Number(e.target.value)); key.current = crypto.randomUUID(); }} /></label>{isOperator && <label className="small"><input type="checkbox" disabled={busy || !canWrite} checked={shared} onChange={e => { setShared(e.target.checked); key.current = crypto.randomUUID(); }} />Create a shared check and any shared follow-up</label>}<button disabled={!canWrite || busy || !Number.isInteger(age) || age < 1 || age > 3650} onClick={evaluate}>{busy ? "Checking…" : "Check latest reported observation"}</button></div>
    <p className="small muted">Private checks and their follow-ups stay with you. Shared checks use shared observations and assign any proposed follow-up to the approved assumption’s author. Automated shared checks require explicit investment-maintenance opt-in.</p>
    <label className="small"><input type="checkbox" checked={personal} onChange={e => { setPersonal(e.target.checked); setCursor(""); }} />Include my private checks</label>
    {failure && <p className="error-box" role="alert">{failure}</p>}{!checks.data && <Loading error={checks.error} />}{checks.data && rows.length === 0 && <p className="small muted">No checks in this view.</p>}
    {checks.data && <p className="small muted">Newest first · Up to 25 checks per page · Retained cutoff {dt(checks.data.knowledge_cutoff)}. Follow-up assignment histories are available through the linked review.</p>}
    {(checks.data?.unavailable_count ?? 0) > 0 && <p className="small muted">Some retained checks are unavailable under current source access. Continue to older pages for other eligible checks.</p>}
    {rows.slice(0, 1).map(row => <ObservationCheckResult key={row.id} row={row} />)}{rows.length > 1 && <details key={`${personal}:${cursor}`}><summary>Other checks on this page ({rows.length - 1})</summary>{rows.slice(1).map(row => <ObservationCheckResult key={row.id} row={row} />)}</details>}
    <div className="row"><button type="button" disabled={!cursor || checks.loading} onClick={() => setCursor("")}>Newest checks</button><button type="button" disabled={!checks.data?.next_cursor || checks.loading} onClick={() => setCursor(checks.data!.next_cursor!)}>Older checks</button></div>
  </section>;
}
