import { useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { dt } from "../../format";
import { useApi, useAuthorityScopeKey } from "../../hooks";
import { CitationChip } from "../intel/CitationChip";
import { TableRegion, Loading } from "../ui";
import type { InvestmentPage } from "./monitorTypes";
import { EvidenceSelection } from "./EvidenceSelection";
import { shiftDecimal } from "./decimal";
import type { MetricDefinitionView, FinancialInputView, FinancialObservationView, ExpectationView, ExpectationComparison } from "./metricContracts";

type Metric = MetricDefinitionView;
type FinancialInput = FinancialInputView
  & Partial<Omit<FinancialObservationView, keyof FinancialInputView>>
  & Partial<Omit<ExpectationView, keyof FinancialInputView>>;
type Comparison = ExpectationComparison;
interface Quote { id: string; quote: string; source_title?: string; requires_sharing: boolean }
const units = ["currency", "currency_per_share", "fraction", "percentage_points", "shares", "multiple", "count"];
const periods = ["quarter", "annual", "instant", "trailing", "forward", "run_rate"];

function displayDecimal(value: string, places = 0): string {
  const [coefficient, exponent] = value.toLowerCase().split("e");
  const scale = exponent === undefined ? 0 : Number(exponent);
  if (!Number.isInteger(scale) || Math.abs(scale) > 100) return value;
  return shiftDecimal(coefficient, places + scale);
}

function amount(value: FinancialInput["value"]) {
  const number = displayDecimal(value.value);
  return `${number} ${value.currency ?? value.unit.replaceAll("_", " ")}`;
}

export function FinancialMetrics({ entityId, fundId }: { entityId: string; fundId?: string }) {
  const { configuration } = useApp();
  const authorityScopeKey = useAuthorityScopeKey();
  if (!configuration?.navigation.some(view => view.capability === "portfolio")) return null;
  return <FinancialMetricsPanel key={`${entityId}:${fundId ?? ""}:${authorityScopeKey}`} entityId={entityId} fundId={fundId} />;
}

function FinancialMetricsPanel({ entityId, fundId }: { entityId: string; fundId?: string }) {
  const { me, readOnly, asOf } = useApp();
  const [includeHistory, setIncludeHistory] = useState(false);
  const [metricFilter, setMetricFilter] = useState("");
  const [initial, setInitial] = useState<FinancialInput | null>(null);
  const metrics = useApi<Metric[]>("/intel/investments/metrics");
  const [observationCursor, setObservationCursor] = useState(""), [expectationCursor, setExpectationCursor] = useState("");
  const [params, setParams] = useSearchParams();
  const recordId = params.get("financial_input"), recordKind = params.get("financial_kind");
  const pinned = useApi<FinancialInput>(recordId && (recordKind === "observation" || recordKind === "expectation") ? `/intel/investments/${recordKind}s/${encodeURIComponent(recordId)}?entity_id=${encodeURIComponent(entityId)}${recordKind === "expectation" && fundId ? `&fund_id=${encodeURIComponent(fundId)}` : ""}` : null);
  const observationPage = useApi<InvestmentPage<FinancialInput>>(`/intel/investments/observations?paged=true&limit=25&entity_id=${encodeURIComponent(entityId)}&current_only=${!includeHistory}${metricFilter ? `&metric_id=${encodeURIComponent(metricFilter)}` : ""}${observationCursor ? `&cursor=${encodeURIComponent(observationCursor)}` : ""}`);
  const expectationPage = useApi<InvestmentPage<FinancialInput>>(`/intel/investments/expectations?paged=true&limit=25&entity_id=${encodeURIComponent(entityId)}&current_only=${!includeHistory}${metricFilter ? `&metric_id=${encodeURIComponent(metricFilter)}` : ""}${fundId ? `&fund_id=${encodeURIComponent(fundId)}` : ""}${expectationCursor ? `&cursor=${encodeURIComponent(expectationCursor)}` : ""}`);
  const observations = { ...observationPage, data: observationPage.data?.items ?? null };
  const expectations = { ...expectationPage, data: expectationPage.data?.items ?? null };
  function pinRecord(kind: string, identifier: string) {
    setMode(null); setInitial(null);
    setParams(previous => { const next = new URLSearchParams(previous); next.set("financial_input", identifier); next.set("financial_kind", kind); return next; });
  }
  function clearPinned() { setParams(previous => { const next = new URLSearchParams(previous); next.delete("financial_input"); next.delete("financial_kind"); return next; }); }
  function resetPages() { setObservationCursor(""); setExpectationCursor(""); setSelectedObservation(""); setSelectedExpectation(""); setComparison(null); }
  const [mode, setMode] = useState<"observation" | "expectation" | "definition" | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [selectedObservation, setSelectedObservation] = useState("");
  const [selectedExpectation, setSelectedExpectation] = useState("");
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [useFX, setUseFX] = useState(false);
  const [fxRate, setFxRate] = useState("");
  const [fxBasis, setFxBasis] = useState("");
  const [fxEvidence, setFxEvidence] = useState<string[]>([]);
  const [fxRationale, setFxRationale] = useState("");
  const selectedActual = observations.data?.find(row => row.id === selectedObservation);
  const selectedExpected = expectations.data?.find(row => row.id === selectedExpectation);
  const canConvert = !!selectedActual?.value.currency && !!selectedExpected?.value.currency
    && selectedActual.value.currency !== selectedExpected.value.currency
    && ["currency", "currency_per_share"].includes(selectedActual.value.unit)
    && selectedActual.value.unit === selectedExpected.value.unit;
  useEffect(() => { setUseFX(false); setFxRate(""); setFxBasis(""); setFxEvidence([]); setFxRationale(""); }, [selectedObservation, selectedExpectation]);
  const fxReady = !useFX || (canConvert && fxRate.trim() && fxBasis && fxEvidence.length === 1 && fxRationale.trim().length >= 20);
  const canWrite = !readOnly && !asOf && ["analyst", "operator", "admin"].includes(me?.role ?? "");
  const isOperator = ["operator", "admin"].includes(me?.role ?? "");
  function saved() { resetPages(); pinned.reload(); setInitial(null); setMode(null); metrics.reload(); observations.reload(); expectations.reload(); setComparison(null); }
  async function compare() {
    setBusy(true); setMessage(""); setComparison(null);
    try { setComparison(await api.post<Comparison>("/intel/investments/comparisons", { observation_id: selectedObservation, expectation_id: selectedExpectation,
      ...(useFX && selectedActual && selectedExpected ? { fx_conversion: {
        from_currency: selectedActual.value.currency, to_currency: selectedExpected.value.currency,
        rate: fxRate, rate_basis: fxBasis, period: selectedActual.period,
        evidence_id: fxEvidence[0], rationale: fxRationale,
      } } : {}),
    })); }
    catch (e) { setMessage(friendly(e)); } finally { setBusy(false); }
  }
  return <section className="panel stack" style={{ marginBlock: 16 }} aria-label="Financial observations and expectations">
    <div className="row between"><h2>Financial observations and expectations</h2>{canWrite && <div className="row" style={{ flexWrap: "wrap" }}><button onClick={() => { setInitial(null); setMode("observation"); }}>Record observation</button><button onClick={() => { setInitial(null); setMode("expectation"); }}>Set private expectation</button>{isOperator && <button onClick={() => { setInitial(null); setMode("definition"); }}>Define metric</button>}</div>}</div>
    <p className="small muted">Compare source observations with your own dated assumptions. Entered values retain their evidence; they are not automatically verified facts.</p>
    {message && <p role="alert" className="error-box">{message}</p>}
    {recordId && <section className="card stack" aria-label="Selected financial record"><div className="row between"><h3>Selected financial record</h3><button type="button" onClick={clearPinned}>Close selected record</button></div>{!pinned.data ? <Loading error={pinned.error ?? (recordKind !== "observation" && recordKind !== "expectation" ? "Choose a valid financial record type" : null)} /> : <><strong>{amount(pinned.data.value)} · {pinned.data.is_current ? "Current revision" : "Earlier revision"}</strong><p className="small">{pinned.data.metric_id} · {pinned.data.period.start}–{pinned.data.period.end} · {pinned.data.accounting_basis} · {pinned.data.consolidation_scope} · Recorded {dt(pinned.data.recorded_at)}.</p>{pinned.data.expected_range && <p>Inclusive range {pinned.data.expected_range.lower}–{pinned.data.expected_range.upper}.</p>}{pinned.data.evidence_id ? <CitationChip ev={pinned.data.evidence_id} /> : <p>{pinned.data.rationale}</p>}<details><summary>Source and revision details</summary><p className="small">Record {pinned.data.id}{pinned.data.available_at && <> · Source available {dt(pinned.data.available_at)}</>} · {pinned.data.visibility === "private" ? "Private" : "Workspace"}.</p>{pinned.data.evidence_ids?.map(identifier => <CitationChip key={identifier} ev={identifier} />)}</details><p className="small muted">Exact retained input at {dt(pinned.data.knowledge_cutoff)}. List pages retain their own cutoff. Viewing a predecessor never changes saved comparisons or approved assumptions.</p><div className="row">{(pinned.data.previous_id || pinned.data.supersedes_id) && <button type="button" onClick={() => pinRecord(recordKind!, (pinned.data!.previous_id ?? pinned.data!.supersedes_id)!)}>Open previous input</button>}{pinned.data.successor_id && <button type="button" onClick={() => pinRecord(recordKind!, pinned.data!.successor_id!)}>Open successor input</button>}<button type="button" disabled={!canWrite || pinned.data.owner_id !== me?.user_id || !pinned.data.is_current || (pinned.data.visibility === "workspace" && !isOperator)} onClick={() => { setInitial(pinned.data); setMode(recordKind as "observation" | "expectation"); }}>{recordKind === "observation" ? "Correct selected observation" : "Revise selected expectation"}</button></div></>}</section>}
    {mode && canWrite && <FinancialInputEditor key={`${mode}:${initial?.id ?? "new"}`} initial={initial ?? undefined} mode={mode} entityId={entityId} fundId={fundId} metrics={metricFilter && !initial && mode !== "definition" ? (metrics.data ?? []).filter(row => row.id === metricFilter) : metrics.data ?? []} onClose={() => setMode(null)} onSaved={saved} />}
    <label>Financial metric filter<select value={metricFilter} onChange={e => { setMetricFilter(e.target.value); resetPages(); clearPinned(); setMode(null); setInitial(null); setComparison(null); setSelectedObservation(""); setSelectedExpectation(""); }}><option value="">All financial metrics</option>{metrics.data?.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}</select></label>
    <label className="small"><input type="checkbox" checked={includeHistory} onChange={e => { setIncludeHistory(e.target.checked); resetPages(); setComparison(null); setSelectedObservation(""); setSelectedExpectation(""); }} />Include earlier revisions and corrected observations</label><p className="small muted">Observation and expectation pages each show up to 25 records. Current-revision status checks replacements outside the loaded pages. Saved comparisons and approved assumptions retain their original inputs.</p>
    {!metrics.data || !observations.data || !expectations.data ? <><Loading error={metrics.error ?? observations.error ?? expectations.error} /><button onClick={() => { metrics.reload(); observations.reload(); expectations.reload(); }}>Refresh financial inputs</button></> : <>
      {((observationPage.data?.unavailable_count ?? 0) + (expectationPage.data?.unavailable_count ?? 0)) > 0 && <p className="small muted">Some financial inputs on these pages are unavailable because supporting source access changed. Continue to later pages to view other available records; historical dates do not restore withdrawn access.</p>}
      {!observations.data.length && !expectations.data.length ? <p className="small muted">No financial inputs match these filters at this cutoff.</p> : <TableRegion label="Financial observations and expectations table"><table><thead><tr><th>Kind</th><th>Metric and period</th><th>Value</th><th>Basis</th><th>Recorded</th><th>Evidence or rationale</th><th>Revision</th></tr></thead><tbody>{[...observations.data, ...expectations.data].map(input => <tr key={input.id}>
        <td>{input.source_kind?.replaceAll("_", " ") ?? "Private expectation"}{input.sample_inputs && <span className="badge warn">Sample data</span>}</td><td>{metrics.data?.find(m => m.id === input.metric_id)?.name ?? input.metric_id}<div className="small muted">{input.period.start} – {input.period.end}</div></td><td>{amount(input.value)}{input.expected_range && <div className="small muted">Range {input.expected_range.lower}–{input.expected_range.upper} (inclusive)</div>}</td><td>{input.accounting_basis}<div className="small muted">{input.consolidation_scope}</div></td><td>{dt(input.recorded_at)}</td><td>{input.evidence_id ? <CitationChip ev={input.evidence_id} /> : <span className="small">{input.rationale}</span>}<span className="badge">{input.visibility === "private" ? "Private" : "Workspace"}</span></td>
        <td><button type="button" onClick={() => pinRecord(input.evidence_id ? "observation" : "expectation", input.id)}>Open exact record</button><span className="badge">{input.is_current === false ? "Earlier revision" : "Current revision"}</span><button type="button" disabled={!canWrite || input.owner_id !== me?.user_id || input.is_current === false || (input.visibility === "workspace" && !isOperator)} onClick={() => { setInitial(input); setMode(input.evidence_id ? "observation" : "expectation"); }}>{input.evidence_id ? "Correct observation" : "Revise expectation"}</button><details><summary>Retained revision details</summary><p className="small">Record {input.id}{(input.previous_id || input.supersedes_id) && <> · Replaces {input.previous_id ?? input.supersedes_id}</>}{input.successor_id && <> · Replaced by {input.successor_id}</>}{input.available_at && <> · Source available {dt(input.available_at)}</>}</p></details></td>
      </tr>)}</tbody></table></TableRegion>}
      <div className="stack small" aria-label="Financial input pages"><div className="row"><strong>Observation pages</strong><button type="button" disabled={!observationCursor} onClick={() => { setObservationCursor(""); setSelectedObservation(""); setComparison(null); }}>Newest observations</button><button type="button" disabled={!observationPage.data?.next_cursor} onClick={() => { setObservationCursor(observationPage.data!.next_cursor!); setSelectedObservation(""); setComparison(null); }}>Older observations</button>{observationPage.data && <span>Cutoff {dt(observationPage.data.knowledge_cutoff)}</span>}</div><div className="row"><strong>Expectation pages</strong><button type="button" disabled={!expectationCursor} onClick={() => { setExpectationCursor(""); setSelectedExpectation(""); setComparison(null); }}>Newest expectations</button><button type="button" disabled={!expectationPage.data?.next_cursor} onClick={() => { setExpectationCursor(expectationPage.data!.next_cursor!); setSelectedExpectation(""); setComparison(null); }}>Older expectations</button>{expectationPage.data && <span>Cutoff {dt(expectationPage.data.knowledge_cutoff)}</span>}</div></div>
      {canWrite && observations.data.length > 0 && expectations.data.length > 0 && <div className="stack">
        <div className="row" style={{ flexWrap: "wrap" }}><label>Observation<select value={selectedObservation} onChange={e => { setSelectedObservation(e.target.value); setComparison(null); }}><option value="">Choose an observation</option>{observations.data.map(input => <option key={input.id} value={input.id}>{input.metric_id} · {input.period.end} · {amount(input.value)} · Recorded {dt(input.recorded_at)}</option>)}</select></label><label>Expectation revision<select value={selectedExpectation} onChange={e => { setSelectedExpectation(e.target.value); setComparison(null); }}><option value="">Choose your expectation</option>{expectations.data.map(input => <option key={input.id} value={input.id}>{input.metric_id} · {input.period.end} · {amount(input.value)}{input.expected_range ? ` · Range ${input.expected_range.lower}–${input.expected_range.upper}` : ""} · Recorded {dt(input.recorded_at)}</option>)}</select></label><button disabled={busy || !selectedObservation || !selectedExpectation || !fxReady} onClick={compare}>{busy ? "Comparing…" : "Compare expectations"}</button></div>
        {canConvert && <fieldset disabled={busy} className="stack min-w-0">
          <legend>Explicit comparison currency conversion</legend>
          <label className="row"><input type="checkbox" checked={useFX} onChange={e => { setUseFX(e.target.checked); setComparison(null); }} />Convert the observation into the expectation currency using a cited rate</label>
          {useFX && <>
            <p className="small">{selectedActual!.value.currency} → {selectedExpected!.value.currency} · {selectedActual!.period.start}–{selectedActual!.period.end}. The rate means units of {selectedExpected!.value.currency} per 1 {selectedActual!.value.currency}. Both input periods must match.</p>
            <div className="row" style={{ flexWrap: "wrap" }}><label>Comparison FX rate<input inputMode="decimal" value={fxRate} maxLength={80} onChange={e => { setFxRate(e.target.value); setComparison(null); }} /></label><label>FX rate basis<select value={fxBasis} onChange={e => { setFxBasis(e.target.value); setComparison(null); }}><option value="">Choose a rate basis</option><option value="period_average">Period average</option><option value="period_end">Period end</option><option value="analyst_selected">Analyst selected</option></select></label></div>
            <label>FX conversion rationale<textarea rows={3} minLength={20} maxLength={2000} value={fxRationale} onChange={e => { setFxRationale(e.target.value); setComparison(null); }} /></label>
            <EvidenceSelection value={fxEvidence} onChange={ids => { setFxEvidence(ids); setComparison(null); }} disabled={busy} maxSelection={1} />
            <p className="small muted">Choose exactly one source quotation supporting this period and rate basis. The saved comparison freezes this selection and preserves the original values. This analyst-selected conversion is not an accounting restatement or an independently verified exchange rate.</p>
          </>}
          {!useFX && <p className="small muted">Different currencies remain incompatible until you explicitly supply a supported conversion.</p>}
        </fieldset>}
        {comparison && <div className="panel stack" role="status"><h3>Expectation comparison</h3>{comparison.sample_inputs && <span className="badge warn">Includes sample data</span>}{!comparison.compatible ? <p>Inputs are incompatible: {comparison.incompatibilities.map(key => key.replaceAll("_", " ")).join(", ")}. No financial delta was calculated.</p> : <><p>Observed {comparison.actual}{comparison.comparison_currency ? ` ${comparison.comparison_currency}` : ""} · Point expectation {comparison.expected} · Change from point {comparison.absolute_delta}</p>{comparison.expected_range && <p>Inclusive expected range {comparison.expected_range.lower}–{comparison.expected_range.upper} · Observation is {comparison.range_position ?? "unavailable"}.</p>}<p className="small">Relative change {comparison.relative_delta === null ? "undefined because the expectation is zero" : `${displayDecimal(comparison.relative_delta, 2)}% against the absolute expected value`}.</p></>}{comparison.fx_conversion && <div className="stack small"><strong>Frozen FX conversion</strong><p>Original observation {comparison.fx_conversion.original_actual} {comparison.fx_conversion.from_currency} · Rate {comparison.fx_conversion.rate} {comparison.fx_conversion.to_currency} per {comparison.fx_conversion.from_currency} · {comparison.fx_conversion.rate_basis.replaceAll("_", " ")} · {comparison.fx_conversion.period.start}–{comparison.fx_conversion.period.end}.</p><p>{comparison.fx_conversion.rationale}</p><p>Source available {dt(comparison.fx_conversion.source_available_at)} <CitationChip ev={comparison.fx_conversion.evidence_id} /></p><p className="muted">{comparison.fx_conversion.qualification}</p></div>}<div className="row"><button type="button" onClick={() => pinRecord("observation", comparison.observation_id)}>Open comparison observation</button><button type="button" onClick={() => pinRecord("expectation", comparison.expectation_id)}>Open comparison expectation</button></div><p className="small muted">{comparison.is_prior_expectation ? "This expectation was recorded before the source observation became available." : "Retrospective comparison: this expectation was recorded after the source became available."}</p></div>}
      </div>}
    </>}
  </section>;
}

function FinancialInputEditor({ mode, entityId, fundId, metrics, initial, onClose, onSaved }: {
  mode: "observation" | "expectation" | "definition"; entityId: string; fundId?: string; metrics: Metric[]; initial?: FinancialInput; onClose: () => void; onSaved: () => void;
}) {
  const [metricId, setMetricId] = useState(initial?.metric_id ?? metrics[0]?.id ?? "");
  const metric = metrics.find(m => m.id === metricId);
  const [value, setValue] = useState(initial ? displayDecimal(initial.value.value) : "");
  const [hasRange, setHasRange] = useState(!!initial?.expected_range), [lower, setLower] = useState(initial?.expected_range?.lower ?? ""), [upper, setUpper] = useState(initial?.expected_range?.upper ?? "");
  const [currency, setCurrency] = useState(initial?.value.currency ?? "");
  const [scale, setScale] = useState("unit");
  const [start, setStart] = useState(initial?.period.start ?? "");
  const [end, setEnd] = useState(initial?.period.end ?? "");
  const [year, setYear] = useState(initial?.period.fiscal_year ?? new Date().getFullYear());
  const [quarter, setQuarter] = useState(initial?.period.fiscal_quarter ?? 1);
  const [basis, setBasis] = useState(initial?.accounting_basis ?? "");
  const [scope, setScope] = useState(initial?.consolidation_scope ?? "");
  const [rationale, setRationale] = useState(initial?.rationale ?? "");
  const [selectedFund, setSelectedFund] = useState(initial?.fund_id ?? fundId ?? "");
  const [quoteQuery, setQuoteQuery] = useState("");
  const [search, setSearch] = useState("");
  const [quote, setQuote] = useState<Quote | null>(null);
  const [shared, setShared] = useState(initial?.visibility === "workspace");
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [unit, setUnit] = useState("currency");
  const [kind, setKind] = useState("quarter");
  const [favorable, setFavorable] = useState("uninterpreted");
  const [sourceKind, setSourceKind] = useState<string>(initial?.source_kind ?? "reported");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const { me } = useApp();
  const funds = useApi<{ funds: { id: string; name: string }[] }>(mode === "expectation" ? "/intel/book" : null);
  const quotes = useApi<Quote[]>(mode === "observation" ? `/intel/drafts/evidence/search?q=${encodeURIComponent(search)}` : null);
  useEffect(() => { const timer = setTimeout(() => setSearch(quoteQuery), 250); return () => clearTimeout(timer); }, [quoteQuery]);
  const [evidenceIds, setEvidenceIds] = useState(initial?.evidence_ids ?? []);
  const lock = useRef(false), requestKey = useRef(crypto.randomUUID());
  const signature = JSON.stringify([metricId, value, currency, scale, start, end, year, quarter, basis, scope, rationale, selectedFund, quote?.id, shared, sourceKind, hasRange, lower, upper, evidenceIds]);
  const previousSignature = useRef(signature);
  if (previousSignature.current !== signature) { previousSignature.current = signature; requestKey.current = crypto.randomUUID(); }
  const monetary = metric?.unit === "currency" || metric?.unit === "currency_per_share";
  async function submit(event: FormEvent) {
    event.preventDefault(); if (lock.current) return;
    lock.current = true; setBusy(true); setMessage("");
    try {
      if (mode === "definition") await api.post("/intel/investments/metrics", { id: key, name, unit, period_kind: kind, favorable_direction: favorable });
      else {
        const input = { entity_id: entityId, metric_id: metricId, value: { value, unit: metric?.unit, currency: monetary ? currency.toUpperCase() : null },
          period: { start: metric?.period_kind === "instant" ? end : start, end, kind: metric?.period_kind, fiscal_year: year, fiscal_quarter: metric?.period_kind === "quarter" ? quarter : null },
          accounting_basis: basis, consolidation_scope: scope, idempotency_key: requestKey.current };
        if (mode === "observation") await api.post("/intel/investments/observations", { ...input, scale, evidence_id: quote?.id, source_kind: sourceKind, visibility: shared ? "workspace" : "private", supersedes_id: initial?.id ?? null });
        else await api.post("/intel/investments/expectations", { ...input, fund_id: selectedFund || funds.data?.funds[0]?.id, rationale, expected_range: hasRange ? { lower, upper } : null, previous_id: initial?.id ?? null, thesis_id: initial?.thesis_id ?? null, evidence_ids: evidenceIds });
      }
      onSaved();
    } catch (e) { setMessage(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  return <form className="panel stack" onSubmit={submit}>
    <div className="row between"><h3>{mode === "definition" ? "Define a financial metric" : mode === "expectation" ? "Your private expectation" : "Record a cited observation"}</h3><button type="button" disabled={busy} onClick={onClose}>Close</button></div>
    {initial && <div className="banner small"><strong>{mode === "expectation" ? "Create an expectation revision" : "Record a cited correction"}</strong><p>Original value: {amount(initial.value)} · Recorded {dt(initial.recorded_at)}. Saving appends a linked record. Existing comparisons, approved assumptions and reports keep their original inputs.</p>{mode === "observation" && <p>The prefilled value is in normalized base units; select a new supporting quotation and review the source scale before saving. Audience and author remain unchanged.</p>}</div>}
    {message && <p role="alert" className="error-box">{message}</p>}
    <fieldset disabled={busy} className="stack border-0 p-0 m-0 min-w-0">
      {mode === "definition" ? <>
        <div className="row" style={{ flexWrap: "wrap" }}><label>Metric name<input required maxLength={200} value={name} onChange={e => setName(e.target.value)} /></label><label>Stable metric key<input required pattern="[a-z][a-z0-9_]{0,63}" value={key} onChange={e => setKey(e.target.value)} placeholder="operating_margin" /></label></div>
        <div className="row" style={{ flexWrap: "wrap" }}><label>Unit<select value={unit} onChange={e => setUnit(e.target.value)}>{units.map(u => <option key={u} value={u}>{u.replaceAll("_", " ")}</option>)}</select></label><label>Period kind<select value={kind} onChange={e => setKind(e.target.value)}>{periods.map(p => <option key={p} value={p}>{p.replaceAll("_", " ")}</option>)}</select></label><label>Financial interpretation<select value={favorable} onChange={e => setFavorable(e.target.value)}><option value="uninterpreted">No automatic favorable direction</option><option value="higher">Higher is favorable</option><option value="lower">Lower is favorable</option></select></label></div>
        <p className="small muted">Metric dimensions cannot change after creation. A different financial definition needs a different key.</p>
      </> : !metrics.length ? <p>Define a metric before recording financial inputs. An Operator or Admin can define its unit and period kind.</p> : <>
        <div className="row" style={{ flexWrap: "wrap" }}><label>Metric<select disabled={!!initial} value={metricId} onChange={e => { setMetricId(e.target.value); setScale("unit"); }}>{metrics.map(m => <option key={m.id} value={m.id}>{m.name} · {m.unit} · {m.period_kind}</option>)}</select></label><label>{mode === "expectation" ? "Point expectation" : "Value"}<input required inputMode="decimal" value={value} onChange={e => setValue(e.target.value)} /></label>{monetary && <label>Currency<input required pattern="[A-Za-z]{3}" maxLength={3} value={currency} onChange={e => setCurrency(e.target.value)} /></label>}{mode === "observation" && monetary && <label>Source scale<select value={scale} onChange={e => setScale(e.target.value)}>{["unit", "thousand", "million", "billion"].map(s => <option key={s} value={s}>{s}</option>)}</select></label>}</div>
        {mode === "expectation" && <div className="stack"><label className="row"><input type="checkbox" checked={hasRange} onChange={e => setHasRange(e.target.checked)} />Add expected range</label>{hasRange && <><div className="row"><label>Lower expected bound<input required inputMode="decimal" value={lower} onChange={e => setLower(e.target.value)} /></label><label>Upper expected bound<input required inputMode="decimal" value={upper} onChange={e => setUpper(e.target.value)} /></label></div><p className="small muted">Bounds are inclusive and use the point estimate's unit, currency, period and accounting basis. The point must lie inside the range. This analyst-entered interval is not a probability forecast.</p></>}</div>}
        <div className="row" style={{ flexWrap: "wrap" }}>{metric?.period_kind !== "instant" && <label>Period start<input type="date" required value={start} onChange={e => setStart(e.target.value)} /></label>}<label>Period end<input type="date" required value={end} onChange={e => setEnd(e.target.value)} /></label><label>Fiscal year<input type="number" required min={1900} max={2300} value={year} onChange={e => setYear(Number(e.target.value))} /></label>{metric?.period_kind === "quarter" && <label>Fiscal quarter<select value={quarter} onChange={e => setQuarter(Number(e.target.value))}>{[1, 2, 3, 4].map(q => <option key={q} value={q}>{q}</option>)}</select></label>}</div>
        <div className="row" style={{ flexWrap: "wrap" }}><label>Accounting basis<input required maxLength={100} value={basis} onChange={e => setBasis(e.target.value)} placeholder="For example IFRS or US GAAP" /></label><label>Consolidation scope<input required maxLength={100} value={scope} onChange={e => setScope(e.target.value)} placeholder="For example consolidated group" /></label></div>
        {mode === "expectation" ? <><label>Fund<select required disabled={!!initial} value={selectedFund || funds.data?.funds[0]?.id || ""} onChange={e => setSelectedFund(e.target.value)}><option value="">Choose a fund</option>{funds.data?.funds.map(f => <option key={f.id} value={f.id}>{f.name}</option>)}</select></label>{funds.error && <p role="alert">{funds.error}</p>}<label>Rationale<textarea required minLength={10} maxLength={10000} rows={3} value={rationale} onChange={e => setRationale(e.target.value)} /></label><EvidenceSelection value={evidenceIds} onChange={setEvidenceIds} disabled={busy} /><p className="small muted">This expectation stays private. Its recorded time cannot be backdated.</p></>
          : <><label>Observation category<select value={sourceKind} onChange={e => setSourceKind(e.target.value)}><option value="reported">Reported result</option><option value="management_guidance">Management guidance</option><option value="analyst_estimate">Analyst estimate</option><option value="consensus">Entitled consensus source</option></select></label><label>Find supporting evidence<input value={quoteQuery} onChange={e => setQuoteQuery(e.target.value)} placeholder="Search source quotations" /></label>{quotes.error && <p role="alert">{quotes.error}</p>}{quotes.loading && <p className="small muted">Finding evidence…</p>}<label>Supporting quotation<select required value={quote?.id ?? ""} onChange={e => { const chosen = quotes.data?.find(q => q.id === e.target.value) ?? null; setQuote(chosen); if (chosen?.requires_sharing && !initial) setShared(false); }}><option value="">Choose a source quotation</option>{quotes.data?.map(q => <option key={q.id} value={q.id} disabled={initial?.visibility === "workspace" && q.requires_sharing}>{q.source_title ?? "Source"} · {q.quote.slice(0, 160)}</option>)}</select></label>{quote && <blockquote className="small">{quote.quote.slice(0, 1500)} <CitationChip ev={quote.id} /></blockquote>}{["operator", "admin"].includes(me?.role ?? "") && <label className="row"><input type="checkbox" checked={shared} disabled={!!initial || !quote || quote.requires_sharing} onChange={e => setShared(e.target.checked)} />Share this entered observation with the workspace</label>}<p className="small muted">Private source evidence remains private. Shared observations require evidence already available to the workspace.</p></>}
      </>}
      <button type="submit" className="primary" disabled={busy || (mode !== "definition" && !metrics.length)}>{busy ? "Saving…" : mode === "definition" ? "Create metric definition" : mode === "expectation" ? initial ? "Save expectation revision" : "Save private expectation" : initial ? "Save cited correction" : "Save cited observation"}</button>
    </fieldset>
  </form>;
}
