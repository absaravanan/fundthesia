import { useState } from "react";
import { useSearchParams } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { dt } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { SelectField, SelectOption } from "../SelectField";
import { TableRegion, Loading, Section } from "../ui";
import { performancePercent as pct, type Benchmark, type PerformanceRecord } from "./performanceTypes";
import type { InvestmentPage } from "./monitorTypes";

interface PerformanceChoice { id: string; title: string; recorded_at: string; source_name: string; sample_inputs: boolean; start: string; end: string; currency: string }

export function PerformancePanel({ fundId }: { fundId: string }) {
  const { me, asOf } = useApp();
  return <PerformanceContents key={`${fundId}:${me?.workspace_id}:${me?.user_id}:${me?.role}:${asOf ?? "live"}`} fundId={fundId} />;
}

function PerformanceContents({ fundId }: { fundId: string }) {
  const benchmark = useApi<Benchmark | null>(`/intel/investments/performance/benchmark?fund_id=${encodeURIComponent(fundId)}`);
  const [cursor, setCursor] = useState("");
  const records = useApi<InvestmentPage<PerformanceChoice>>(`/intel/investments/performance/records?fund_id=${encodeURIComponent(fundId)}&paged=true&limit=25${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`);
  const [params, setParams] = useSearchParams();
  const selected = params.get("portfolio_performance") ?? "";
  const [start, setStart] = useQueryParam("portfolio_performance_start");
  const [end, setEnd] = useQueryParam("portfolio_performance_end");
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  function selectRecord(value: string) { setParams(previous => { const next = new URLSearchParams(previous); if (value) next.set("portfolio_performance", value); else next.delete("portfolio_performance"); next.delete("portfolio_performance_start"); next.delete("portfolio_performance_end"); return next; }); setError(""); }
  const query = new URLSearchParams({ fund_id: fundId }); if (start) query.set("start", start); if (end) query.set("end", end);
  const record = useApi<PerformanceRecord>(selected ? `/intel/investments/performance/records/${encodeURIComponent(selected)}?${query}` : null);
  async function download() { if (!record.data || busy) return; setBusy(true); setError(""); try { const file = await api.blob(`/intel/investments/performance/records/${encodeURIComponent(selected)}/source?fund_id=${encodeURIComponent(fundId)}`); const url = URL.createObjectURL(file); const link = document.createElement("a"); link.href = url; link.download = `performance-${selected}.csv`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); } catch (e) { setError(friendly(e)); } finally { setBusy(false); } }
  const data = record.data, summary = data?.summary;
  return <Section title="Performance"><div className="stack"><p className="small muted">Imported official performance contains provider-reported returns and contributions under an explicitly accepted source file. Snapshot contribution estimates remain research calculations using holdings weights; they are not authoritative fund performance.</p>
    {benchmark.error && <Loading error={benchmark.error} />}
    <p className="small">Current fund benchmark: {benchmark.data?.settings.benchmark_name ?? "Unconfigured"}. Base reporting currency: {benchmark.data?.settings.conventions.currency ?? "Unconfigured"}. Missing benchmark data leaves the active comparison unavailable.</p>
    <label>Accepted provider performance record<SelectField value={selected} onValueChange={selectRecord}><SelectOption value="">Choose accepted record</SelectOption>{selected && !records.data?.items.some(row => row.id === selected) && <SelectOption value={selected}>{record.data?.inputs.title ?? "Selected record from another page"} · {selected.slice(-6)}</SelectOption>}{records.data?.items.map(row => <SelectOption key={row.id} value={row.id}>{row.title} · {row.start}–{row.end} · {row.currency} · {dt(row.recorded_at)} · {row.id.slice(-6)}</SelectOption>)}</SelectField></label>{records.error && <Loading error={records.error} />}{records.loading && <Loading />}{records.data?.items.length === 0 && <p className="small muted">No permitted accepted provider records on this page. An Operator can configure a provider and stage a source file in Sources &amp; integrations.</p>}
    {records.data && <p className="small muted">Newest accepted records first · Up to 25 per page · Retained cutoff {dt(records.data.knowledge_cutoff)}. The selected record stays open while browsing history.</p>}
    {(records.data?.unavailable_count ?? 0) > 0 && <p className="small muted">Some retained records are unavailable under current provider access. Continue to older pages for other permitted records.</p>}
    <div className="row"><button type="button" disabled={!cursor || records.loading} onClick={() => setCursor("")}>Newest performance records</button><button type="button" disabled={!records.data?.next_cursor || records.loading} onClick={() => setCursor(records.data!.next_cursor!)}>Older performance records</button></div>
    {selected && <><div className="row"><label>Start valuation date<input type="date" value={start} onChange={event => setStart(event.target.value)} /></label><label>End valuation date<input type="date" value={end} onChange={event => setEnd(event.target.value)} /></label></div><p className="small muted">Use exact source valuation boundaries. Periods must be contiguous; partial-period interpolation is unavailable.</p>{record.loading || record.error ? <Loading error={record.error} /> : null}</>}
    {data && summary && <div className="stack"><h3>{data.inputs.title}</h3>{data.inputs.sample_inputs && <span className="badge warn">Sample performance inputs</span>}<p className="small">Method: {summary.method}. Source: {data.inputs.provider.settings.name}. Accepted {dt(data.recorded_at)} by {data.accepted_by}.</p><p className="small">Frozen benchmark: {data.inputs.benchmark.settings.benchmark_name ?? "Unconfigured"}. {summary.start} → {summary.end} · {summary.period_count} source periods · {data.inputs.metadata.conventions.currency}.</p>
      {data.dependency_warnings.map(warning => <p className="banner small" key={warning}>{warning}</p>)}
      <div className="tiles"><div className="tile stack"><span className="label">Eligible linked fund return</span><strong>{pct(summary.fund_return)}</strong></div><div className="tile stack"><span className="label">Eligible linked benchmark return</span><strong>{pct(summary.benchmark_return)}</strong></div><div className="tile stack"><span className="label">Active difference (percentage points)</span><strong>{summary.active_return === null ? "Unavailable" : `${(Number(summary.active_return) * 100).toFixed(4)} pp`}</strong></div></div>
      <p className="small">Fund fee treatment: {data.inputs.metadata.conventions.fee_basis.replaceAll("_", " ")}; benchmark fee treatment: {data.inputs.metadata.conventions.benchmark_fee_basis.replaceAll("_", " ")}. {summary.active_method}. Contiguous window: {summary.window_contiguous ? "yes" : "no"}. Minimum provider-reported holdings coverage: {pct(summary.coverage.covered_weight_fraction)}; priced coverage: {pct(summary.coverage.priced_weight_fraction)}.</p>
      <TableRegion label="Provider performance periods table"><table><thead><tr><th>Valuation dates</th><th>Provider return</th><th>Return scope</th><th>Known / priced weights</th><th>Provider benchmark</th></tr></thead><tbody>{summary.periods.map(period => <tr key={period.start}><td>{period.start} → {period.end}</td><td>{pct(period.fund_return)}</td><td>{period.return_scope.replaceAll("_", " ")}</td><td>{pct(period.covered_weight_fraction)} / {pct(period.priced_weight_fraction)}</td><td>{pct(period.benchmark_return)}</td></tr>)}</tbody></table></TableRegion>
      {summary.periods.map(period => <details key={period.start}><summary>Provider contribution table · {period.start} → {period.end} · {period.contribution_scope}</summary><p className="small muted">Arithmetic period contributions supplied by the provider. No contributions are linked across periods or inferred from current holdings.</p><TableRegion label="Provider period contributions table"><table><thead><tr><th>Instrument</th><th>Provider period contribution</th></tr></thead><tbody>{period.contributions.map(row => <tr key={row.instrument_id}><td>{row.instrument_name}</td><td>{pct(row.contribution_fraction)}</td></tr>)}</tbody></table></TableRegion><p className="small">Explicit provider residual: {pct(period.residual_fraction)}.</p></details>)}
      <details><summary>Frozen conventions, coverage and source lineage</summary><dl>{Object.entries(data.inputs.metadata.conventions).map(([key, value]) => <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{value}</dd></div>)}</dl><p className="small">{data.inputs.period_boundary}</p><p className="small">Source file: {data.inputs.source.filename}. SHA-256: {data.inputs.source.checksum}. {data.inputs.source.description}</p><p className="small">Content fingerprint: {data.content_hash}.</p><ul className="small muted">{[...data.inputs.coverage_warnings, ...summary.limitations].map((value, index) => <li key={index}>{value}</li>)}</ul></details>
      {data.source_file_export_allowed && <button disabled={busy} onClick={download}>Download original provider CSV</button>}
    </div>}{error && <p className="error" role="alert">{error}</p>}</div></Section>;
}
