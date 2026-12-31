import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { dt } from "../../format";
import { useApi, useAuthorityScopeKey } from "../../hooks";
import { SelectField, SelectOption } from "../SelectField";
import { CitationChip } from "../intel/CitationChip";
import { Loading } from "../ui";
import { EvidenceSelection } from "./EvidenceSelection";
import type { ExpectationComparison, FinancialInputView, MetricPeriod } from "./metricContracts";
import type { InvestmentPage } from "./monitorTypes";

type Input = FinancialInputView & { is_current?: boolean; source_kind?: string; available_at?: string; evidence_id?: string; expected_range?: { lower: string; upper: string } | null };
type Result = Omit<ExpectationComparison, "id">;
interface Preview { comparison: Result; observation: Input; expectation: Input; knowledge_cutoff: string; qualification: string }

export function FindingExpectationComparison({ findingId, fundId }: { findingId: string; fundId: string }) {
  const authority = useAuthorityScopeKey();
  return <FindingExpectationComparisonPanel key={`${findingId}:${fundId}:${authority}`} findingId={findingId} fundId={fundId} />;
}

function FindingExpectationComparisonPanel({ findingId, fundId }: { findingId: string; fundId: string }) {
  const { me, readOnly, asOf } = useApp();
  const [open, setOpen] = useState(false), [cursor, setCursor] = useState(""), [observationId, setObservationId] = useState(""), [expectationId, setExpectationId] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null), [error, setError] = useState(""), [busy, setBusy] = useState(false), [saved, setSaved] = useState(false);
  const observations = useApi<InvestmentPage<Input> & { qualification: string }>(open ? `/intel/investments/finding-financial-inputs?finding_id=${encodeURIComponent(findingId)}&fund_id=${encodeURIComponent(fundId)}&limit=10${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}` : null);
  const observed = observations.data?.items.find(row => row.id === observationId);
  const cutoff = observations.data?.knowledge_cutoff;
  const [expectationCursor, setExpectationCursor] = useState("");
  const expectationPage = useApi<InvestmentPage<Input>>(observed && cutoff ? `/intel/investments/expectations?fund_id=${encodeURIComponent(fundId)}&entity_id=${encodeURIComponent(observed.entity_id)}&metric_id=${encodeURIComponent(observed.metric_id)}&as_of=${encodeURIComponent(cutoff)}&paged=true&limit=25${expectationCursor ? `&cursor=${encodeURIComponent(expectationCursor)}` : ""}` : null);
  const expectations = { ...expectationPage, data: expectationPage.data?.items ?? null };
  const selectedExpected = expectations.data?.find(row => row.id === expectationId);
  const [useFX, setUseFX] = useState(false), [fxRate, setFxRate] = useState(""), [fxBasis, setFxBasis] = useState("");
  const [fxEvidence, setFxEvidence] = useState<string[]>([]), [fxRationale, setFxRationale] = useState("");
  useEffect(() => { setUseFX(false); setFxRate(""); setFxBasis(""); setFxEvidence([]); setFxRationale(""); }, [observationId, expectationId]);
  const canConvert = !!observed?.value.currency && !!selectedExpected?.value.currency && observed.value.currency !== selectedExpected.value.currency
    && ["currency", "currency_per_share"].includes(observed.value.unit) && observed.value.unit === selectedExpected.value.unit;
  const fxReady = !useFX || (canConvert && fxRate.trim() && fxBasis && fxEvidence.length === 1 && fxRationale.trim().length >= 20);
  const selection = { observation_id: observationId, expectation_id: expectationId,
    ...(useFX && observed && selectedExpected ? { fx_conversion: {
      from_currency: observed.value.currency, to_currency: selectedExpected.value.currency, rate: fxRate,
      rate_basis: fxBasis, period: observed.period as MetricPeriod, evidence_id: fxEvidence[0], rationale: fxRationale,
    } } : {}),
  };
  const lock = useRef(false);
  const writable = !readOnly && !asOf && ["analyst", "operator", "admin"].includes(me?.role ?? "");
  function clear() { setPreview(null); setError(""); setSaved(false); }
  async function perform(fn: () => Promise<void>) { if (lock.current) return; lock.current = true; setBusy(true); setError(""); try { await fn(); } catch (e) { setPreview(null); setSaved(false); setError(friendly(e)); } finally { lock.current = false; setBusy(false); } }
  return <details className="card" onToggle={event => setOpen(event.currentTarget.open)}><summary>Your private expectation comparison</summary><div className="stack">
    <p className="small muted">Compare an entered observation tied to this finding's exact cited evidence with your own expectation revision for the selected fund. Direct source linkage does not independently verify the entered number. Private expectations and comparisons remain yours.</p>
    {observations.loading && <Loading />}{observations.error && <Loading error={observations.error} />}
    {observations.data && <><p className="small muted">{observations.data.qualification}</p>
      {observations.data.items.length === 0 ? <p className="small muted">No eligible entered observation on this page. No financial surprise has been inferred. Record a cited financial observation on the relevant Directory record to make it available.</p> : <label>Source-linked observation<SelectField value={observationId} disabled={busy} onValueChange={value => { setObservationId(value); setExpectationCursor(""); setExpectationId(""); clear(); }}><SelectOption value="">Choose exact observation revision</SelectOption>{observations.data.items.map(row => <SelectOption key={row.id} value={row.id}>{row.source_kind?.replaceAll("_", " ")} · {row.metric_id} · {row.value.value} {row.value.currency ?? row.value.unit} · {row.period.end} · Recorded {dt(row.recorded_at)} · {row.id.slice(-6)}{row.is_current === false ? " · Earlier revision" : ""}</SelectOption>)}</SelectField></label>}
      <div className="row"><button type="button" disabled={busy || !cursor} onClick={() => { setCursor(""); setObservationId(""); setExpectationCursor(""); setExpectationId(""); clear(); }}>Newest source-linked inputs</button><button type="button" disabled={busy || !observations.data.next_cursor} onClick={() => { setCursor(observations.data!.next_cursor!); setObservationId(""); setExpectationCursor(""); setExpectationId(""); clear(); }}>Older source-linked inputs</button></div>
    </>}
    {observed && <><p className="small">Source available {dt(observed.available_at)} · Observation recorded {dt(observed.recorded_at)} · {observed.period.start}–{observed.period.end}.</p>{observed.evidence_id && <CitationChip ev={observed.evidence_id} />}
      <Link to={`/intel/entities/${encodeURIComponent(observed.entity_id)}?fund=${encodeURIComponent(fundId)}&financial_kind=observation&financial_input=${encodeURIComponent(observed.id)}`}>Open Directory financial inputs →</Link>
      {expectations.loading && <Loading />}{expectations.error && <Loading error={expectations.error} />}
      {expectations.data && <><label>Expectation revision<SelectField value={expectationId} disabled={busy} onValueChange={value => { setExpectationId(value); clear(); }}><SelectOption value="">Choose your exact expectation revision</SelectOption>{expectations.data.map(row => <SelectOption key={row.id} value={row.id}>{row.value.value} {row.value.currency ?? row.value.unit} · {row.period.start}–{row.period.end} · Recorded {dt(row.recorded_at)} · {row.id.slice(-6)}{row.is_current === false ? " · Earlier revision" : ""}</SelectOption>)}</SelectField></label><p className="small muted">Paged matching entity/metric expectation revisions at the observation page's retained cutoff. Period, currency and accounting compatibility are checked when previewed. A later estimate is labelled retrospective.</p><div className="row"><button type="button" disabled={busy || !expectationCursor} onClick={() => { setExpectationCursor(""); setExpectationId(""); clear(); }}>Newest expectation choices</button><button type="button" disabled={busy || !expectationPage.data?.next_cursor} onClick={() => { setExpectationCursor(expectationPage.data!.next_cursor!); setExpectationId(""); clear(); }}>Older expectation choices</button></div>{expectations.data.length === 0 && <p className="small muted">No accessible expectation revision for this fund, entity and metric at this cutoff.</p>}</>}
      {canConvert && <fieldset disabled={busy} className="stack min-w-0"><legend>Explicit comparison currency conversion</legend>
        <label className="row"><input type="checkbox" checked={useFX} onChange={e => { setUseFX(e.target.checked); clear(); }} />Convert the observation into the expectation currency using a cited rate</label>
        {useFX && <><p className="small">{observed.value.currency} → {selectedExpected!.value.currency} · {observed.period.start}–{observed.period.end}. Enter units of {selectedExpected!.value.currency} per 1 {observed.value.currency}. Both input periods must match.</p>
          <label>Comparison FX rate<input inputMode="decimal" value={fxRate} maxLength={80} onChange={e => { setFxRate(e.target.value); clear(); }} /></label>
          <label>FX rate basis<select value={fxBasis} onChange={e => { setFxBasis(e.target.value); clear(); }}><option value="">Choose a rate basis</option><option value="period_average">Period average</option><option value="period_end">Period end</option><option value="analyst_selected">Analyst selected</option></select></label>
          <label>FX conversion rationale<textarea rows={3} minLength={20} maxLength={2000} value={fxRationale} onChange={e => { setFxRationale(e.target.value); clear(); }} /></label>
          <EvidenceSelection value={fxEvidence} onChange={ids => { setFxEvidence(ids); clear(); }} disabled={busy} maxSelection={1} />
          <p className="small muted">Select exactly one eligible rate quotation. Preview checks it at the retained cutoff and now. Saving preserves the original amount and this cited conversion; no rate or method is inferred.</p></>}
      </fieldset>}
      <button type="button" disabled={busy || !expectationId || !fxReady} onClick={() => void perform(async () => { setPreview(await api.post<Preview>("/intel/investments/finding-comparison/preview", { ...selection, finding_id: findingId, fund_id: fundId, knowledge_cutoff: cutoff })); setSaved(false); })}>Preview financial comparison</button>
    </>}
    {preview && <section className="panel stack" aria-label="Finding expectation comparison result"><h3>Selected observation versus expectation</h3>
      <div className="row"><span className="badge">Private read-only preview</span><span className="badge">{preview.observation.source_kind?.replaceAll("_", " ")}</span><span className="badge">{preview.comparison.is_prior_expectation ? "Prior expectation" : "Retrospective comparison"}</span>{preview.comparison.sample_inputs && <span className="badge warn">Sample inputs</span>}</div>
      {!preview.comparison.compatible ? <p>Incompatible inputs: {preview.comparison.incompatibilities.join(", ")}. No financial delta was calculated.</p> : <><p>Observed {preview.comparison.actual} {preview.comparison.comparison_currency ?? preview.observation.value.currency ?? preview.observation.value.unit}; explicit point expectation {preview.comparison.expected}; signed absolute delta {preview.comparison.absolute_delta}.</p><p>Relative delta fraction: {preview.comparison.relative_delta ?? "Undefined for a zero point expectation"}. {preview.comparison.favorable === null ? "No favorable point direction inferred." : preview.comparison.favorable ? "The point delta is favorable under the configured financial interpretation." : "The point delta is unfavorable under the configured financial interpretation."}</p>{preview.comparison.expected_range && <p>Inclusive expected range {preview.comparison.expected_range.lower}–{preview.comparison.expected_range.upper}; observation is {preview.comparison.range_position}.</p>}</>}
      {preview.comparison.fx_conversion && <div className="stack small"><strong>Frozen FX conversion</strong><p>Original observation {preview.comparison.fx_conversion.original_actual} {preview.comparison.fx_conversion.from_currency} · Rate {preview.comparison.fx_conversion.rate} {preview.comparison.fx_conversion.to_currency} per {preview.comparison.fx_conversion.from_currency} · {preview.comparison.fx_conversion.rate_basis.replaceAll("_", " ")} · {preview.comparison.fx_conversion.period.start}–{preview.comparison.fx_conversion.period.end}.</p><p>{preview.comparison.fx_conversion.rationale}</p><p>Source available {dt(preview.comparison.fx_conversion.source_available_at)} <CitationChip ev={preview.comparison.fx_conversion.evidence_id} /></p><p className="muted">{preview.comparison.fx_conversion.qualification}</p></div>}
      <Link to={`/intel/entities/${encodeURIComponent(preview.expectation.entity_id)}?fund=${encodeURIComponent(fundId)}&financial_kind=expectation&financial_input=${encodeURIComponent(preview.expectation.id)}`}>Open exact expectation input →</Link>
      <p className="small">Expectation recorded {dt(preview.expectation.recorded_at)}; source available {dt(preview.observation.available_at)}; observation recorded {dt(preview.observation.recorded_at)}; knowledge cutoff {dt(preview.knowledge_cutoff)}.</p><p className="small muted">{preview.qualification}</p>{(preview.observation.is_current === false || preview.expectation.is_current === false) && <p className="banner small">An input has a later eligible revision at this cutoff. This comparison retains the selected earlier values.</p>}
      <details><summary>Input dimensions and retained revisions</summary><p className="small">Observation {preview.observation.id} · {preview.observation.value.unit} {preview.observation.value.currency ?? ""} · {preview.observation.period.start}–{preview.observation.period.end} · {preview.observation.accounting_basis} · {preview.observation.consolidation_scope}. Source available {preview.observation.available_at}; recorded {preview.observation.recorded_at}.</p><p className="small">Expectation {preview.expectation.id} · {preview.expectation.value.unit} {preview.expectation.value.currency ?? ""} · {preview.expectation.period.start}–{preview.expectation.period.end} · {preview.expectation.accounting_basis} · {preview.expectation.consolidation_scope}. Recorded {preview.expectation.recorded_at}.</p></details>
      {writable && <button type="button" disabled={busy || saved || !preview.comparison.compatible} onClick={() => void perform(async () => { await api.post("/intel/investments/comparisons", selection); setSaved(true); })}>Save private comparison</button>}{saved && <p className="small">Private comparison saved. {preview.comparison.is_prior_expectation ? "It is available for an explicit private fund assessment." : "This is retrospective context, not a prior-surprise input."} No assessment or decision was created.</p>}
    </section>}{error && <p role="alert">{error}</p>}
  </div></details>;
}
