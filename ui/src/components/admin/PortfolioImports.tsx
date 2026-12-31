import { useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { dt } from "../../format";
import { useApi } from "../../hooks";
import { TableRegion, Loading } from "../ui";
import { financialPercent, type PortfolioSummaryData, type PortfolioImport, type PortfolioSnapshotSummary } from "../investments/types";

interface ImportJob { task_id: string; fund_id: string; status: string; error: string | null; can_retry_dispatch?: boolean; can_recover_interrupted?: boolean; can_finalize_cancellation?: boolean; recovery_available_at?: string | null; progress: { phase?: string; processed_rows?: number; total_rows?: number | null }; result: { import_id: string } | null }

const fields = ["instrument_id", "ticker", "weight", "quantity", "market_value", "currency", "asset_class"];

function csvHeaders(csv: string): string[] {
  const values: string[] = [];
  let value = "", quoted = false;
  const input = csv.replace(/^\uFEFF/, "");
  for (let index = 0; index < input.length; index++) {
    const character = input[index];
    if (character === '"') {
      if (quoted && input[index + 1] === '"') { value += '"'; index++; }
      else quoted = !quoted;
    } else if (!quoted && (character === "," || character === "\r" || character === "\n")) {
      values.push(value.trim()); value = "";
      if (character !== "," || values.length > 50) return values.slice(0, 50);
    } else value += character;
  }
  return quoted ? [] : [...values, value.trim()].filter(Boolean).slice(0, 50);
}

export function PortfolioImports() {
  const { configuration, me, readOnly, asOf, tokenValue } = useApp();
  const enabled = configuration?.navigation.some(view => view.capability === "portfolio");
  const allowed = !readOnly && ["operator", "admin"].includes(me?.role ?? "") && me?.permissions?.includes("console:manage_connectors");
  const { data, error } = useApi<{ funds: { id: string; name: string }[] }>(enabled && allowed ? "/intel/book?include_positions=false" : null);
  const [params] = useSearchParams();
  const [selected, setSelected] = useState(params.get("portfolio_fund") ?? configuration?.settings.runtime?.portfolio_fund ?? "");
  const fundId = data?.funds.some(f => f.id === selected) ? selected : data?.funds[0]?.id ?? "";
  if (!enabled || !allowed) return null;
  return <section id="portfolio-imports" className="panel stack" style={{ marginBlock: 16 }}>
    <h2>Portfolio imports</h2>
    <p className="small muted">Stage a holdings CSV, review reconciliation, then explicitly accept its snapshot. Accepted holdings and their original source remain immutable.</p>
    {!data ? <Loading error={error} /> : !data.funds.length ? <p>Add a fund record in Directory before importing holdings.</p> : <>
      <label>Fund<select value={fundId} onChange={e => setSelected(e.target.value)} disabled={Boolean(asOf)}>{data.funds.map(f => <option key={f.id} value={f.id}>{f.name}</option>)}</select></label>
      <PortfolioImportForm key={`${configuration?.workspace.id}:${tokenValue}:${fundId}:${asOf ?? "live"}`} fundId={fundId} />
    </>}
  </section>;
}

function PortfolioImportForm({ fundId }: { fundId: string }) {
  const { asOf } = useApp();
  const { data, error, reload } = useApi<PortfolioSummaryData>(`/intel/portfolio/summary?fund_id=${encodeURIComponent(fundId)}`);
  const [csv, setCsv] = useState("");
  const [filename, setFilename] = useState("");
  const [source, setSource] = useState("");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [scope, setScope] = useState("partial_disclosure");
  const [currency, setCurrency] = useState("");
  const [nav, setNav] = useState("");
  const [basis, setBasis] = useState("fraction");
  const [exposure, setExposure] = useState("long_only");
  const [sample, setSample] = useState(false);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [params, setParams] = useSearchParams();
  const taskId = !asOf && params.get("portfolio_fund") === fundId ? params.get("portfolio_import_task") : null;
  const [job, setJob] = useState<ImportJob | null>(null), [jobError, setJobError] = useState(""), [pollRevision, setPollRevision] = useState(0);
  const [previewId, setPreviewId] = useState(""), [positionOffset, setPositionOffset] = useState(0), [issueOffset, setIssueOffset] = useState(0), [historyCursor, setHistoryCursor] = useState("");
  const previewRead = useApi<PortfolioImport>(previewId ? `/intel/portfolio/imports/${encodeURIComponent(previewId)}?paged=true&position_offset=${positionOffset}&issue_offset=${issueOffset}&limit=100` : null);
  const preview = previewRead.data;
  const history = useApi<{ items: PortfolioImport[]; next_cursor: string | null; knowledge_cutoff: string }>(`/intel/portfolio/imports?fund_id=${encodeURIComponent(fundId)}&limit=10${historyCursor ? `&cursor=${encodeURIComponent(historyCursor)}` : ""}`);
  const requestKey = useRef<string>(crypto.randomUUID()), delivered = useRef("");
  function review(identifier: string) { setPreviewId(identifier); setPositionOffset(0); setIssueOffset(0); }
  async function recoverInterrupted() {
    if (!taskId || busy) return;
    setBusy(true); setJobError("");
    try {
      const result = await api.post<{ task_id: string }>(`/intel/portfolio/import-jobs/${encodeURIComponent(taskId)}/recover-interrupted`);
      setJob(null);
      setParams(previous => { const next = new URLSearchParams(previous); next.set("portfolio_import_task", result.task_id); return next; });
      setPollRevision(value => value + 1);
    } catch (e) { setJobError(friendly(e)); } finally { setBusy(false); }
  }
  useEffect(() => {
    if (!taskId) { setJob(null); return; }
    let active = true, timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const value = await api.get<ImportJob>(`/intel/portfolio/import-jobs/${encodeURIComponent(taskId!)}`);
        if (!active) return;
        if (value.fund_id !== fundId) { setJobError("This reconciliation belongs to another fund."); return; }
        setJob(value); setJobError("");
        if (["queued", "running", "cancel_requested"].includes(value.status)) timer = setTimeout(() => void poll(), 1200);
        if (value.status === "succeeded" && value.result && delivered.current !== value.task_id) {
          delivered.current = value.task_id; review(value.result.import_id); setHistoryCursor(""); history.reload(); reload();
        }
      } catch (e) { if (active) { setJob(null); setJobError(friendly(e)); } }
    }
    void poll();
    return () => { active = false; clearTimeout(timer); };
  // Reload functions are stable; task completion must not restart polling on every resource read.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [taskId, fundId, pollRevision]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [accepted, setAccepted] = useState<PortfolioSnapshotSummary | null>(null);
  const live = useRef(true);
  // Ignore completion from an unmounted fund/identity form.
  const generation = useRef(0);
  useEffect(() => { live.current = true; return () => { live.current = false; generation.current++; }; }, []);
  const processing = !!taskId && !jobError && (!job || ["queued", "running", "cancel_requested"].includes(job.status));
  const editable = Boolean(data?.can_import) && !asOf && !busy && !processing;
  const headers = csvHeaders(csv);

  async function stage(event: FormEvent) {
    event.preventDefault();
    if (!editable) return;
    const version = ++generation.current;
    setBusy(true); setMessage(""); setAccepted(null);
    try {
      const result = await api.post<{ task_id: string }>("/intel/portfolio/import-jobs", {
        fund_id: fundId, source_name: source, filename, csv_text: csv,
        effective_at: `${date}T00:00:00Z`, scope, base_currency: currency.toUpperCase(),
        nav: nav || null, exposure_basis: exposure, weight_basis: basis, sample,
        mapping, idempotency_key: requestKey.current,
      });
      if (version === generation.current && live.current) {
        setJob(null); setJobError(""); setPreviewId("");
        setParams(previous => { const next = new URLSearchParams(previous); next.set("portfolio_fund", fundId); next.set("portfolio_import_task", result.task_id); return next; });
      }
    } catch (e) { if (version === generation.current) setMessage(friendly(e)); }
    finally { if (version === generation.current) setBusy(false); }
  }

  async function accept() {
    if (!preview || !editable) return;
    setBusy(true); setMessage("");
    try {
      const result = await api.post<PortfolioSnapshotSummary>(`/intel/portfolio/imports/${encodeURIComponent(preview.id)}/accept?compact=true`, { expected_revision: preview.revision });
      setAccepted(result); setPreviewId(""); setHistoryCursor(""); history.reload(); reload();
      window.dispatchEvent(new Event("fi:resources"));
    } catch (e) { setMessage(friendly(e)); }
    finally { setBusy(false); }
  }

  if (!data) return <><Loading error={error} />{error && <button onClick={reload}>Retry imports</button>}</>;
  if (asOf) return <p className="small muted">Historical portfolio views are read-only. Return to live to import holdings.</p>;
  return <div className="stack">
    {data.snapshot && <p className="small">Accepted snapshot: {dt(data.snapshot.effective_at)} · {data.snapshot.source_name} · {data.snapshot.position_count} disclosed positions</p>}
    {message && <p role="alert" className="error-box">{message}</p>}
    {accepted && <p role="status">Accepted {accepted.position_count} positions. {accepted.coverage.holdings_scope === "partial_disclosure" ? "Undisclosed holdings remain unknown." : "Complete snapshot reconciled."}</p>}
    <form onSubmit={stage} className="stack">
      <fieldset disabled={!editable} className="stack border-0 p-0 m-0 min-w-0" onChange={() => { setPreviewId(""); requestKey.current = crypto.randomUUID(); }}>
        <div className="row" style={{ flexWrap: "wrap", gap: 12 }}>
          <label>Source name<input required value={source} onChange={e => setSource(e.target.value)} placeholder={data.snapshot?.source_name ?? "Portfolio source"} maxLength={200} /></label>
          <label>Holdings date<input required type="date" value={date} max={new Date().toISOString().slice(0, 10)} onChange={e => setDate(e.target.value)} /></label>
          <label>Base currency<input required value={currency} placeholder={data.snapshot?.base_currency ?? "Source portfolio currency"} maxLength={3} pattern="[A-Za-z]{3}" onChange={e => setCurrency(e.target.value)} /></label>
          <label>NAV, optional<input inputMode="decimal" value={nav} onChange={e => setNav(e.target.value)} placeholder="For market-value reconciliation" /></label>
        </div>
        <div className="row" style={{ flexWrap: "wrap", gap: 12 }}>
          <label>Holdings scope<select value={scope} onChange={e => setScope(e.target.value)}><option value="partial_disclosure">Partial disclosure</option><option value="complete_snapshot">Complete snapshot including cash</option></select></label>
          <label>Weights in CSV<select value={basis} onChange={e => setBasis(e.target.value)}><option value="fraction">Fractions: 0.08 means 8%</option><option value="percent">Percentages: 8 means 8%</option></select></label>
          <label>Exposure basis<select value={exposure} onChange={e => setExposure(e.target.value)}><option value="long_only">Long only</option><option value="long_short">Long and short</option></select></label>
          <label className="row"><input type="checkbox" checked={sample} onChange={e => setSample(e.target.checked)} />Sample inputs</label>
        </div>
        <label>Holdings CSV<input type="file" accept=".csv,text/csv" required={!csv} onChange={async e => {
          const file = e.target.files?.[0]; if (!file) return;
          if (file.size > 2_000_000) { setMessage("CSV must be at most 2 MB."); return; }
          try { const text = await file.text(); setCsv(text); setFilename(file.name); setMapping({}); setPreviewId(""); setMessage(""); }
          catch (e) { setMessage(friendly(e)); }
        }} /></label>
        <p className="small muted">Use existing instrument IDs or unambiguous tickers. Required: weight, or market_value with NAV. Foreign currency values need explicit NAV weights. Duplicate lots must be aggregated first.</p>
        {csv && <details><summary>Column mapping</summary><div className="row" style={{ flexWrap: "wrap", gap: 12 }}>{fields.map(field => <label key={field}>{field.replaceAll("_", " ")}<select value={mapping[field] ?? (headers.includes(field) ? field : "")} onChange={e => setMapping(old => { const next = { ...old }; if (e.target.value) next[field] = e.target.value; else delete next[field]; return next; })}><option value="">Use standard column if present</option>{headers.map((header, index) => <option key={`${header}:${index}`} value={header}>{header}</option>)}</select></label>)}</div></details>}
        <p className="small muted">Confirm the source file’s portfolio base currency for this import. {data.snapshot ? `The last accepted snapshot uses ${data.snapshot.base_currency}. ` : ""}Instrument trading currencies can differ from the portfolio base currency.</p>
        <button className="primary" type="submit" disabled={!csv || !source.trim() || !currency.trim() || !editable}>{busy ? "Working…" : "Preview reconciliation"}</button>
      </fieldset>
    </form>
    {taskId && <div className="panel stack" role="status"><strong>Portfolio reconciliation · {job?.status ?? "loading"}</strong><p className="small muted">Checks source rows and known identities. Acceptance remains a separate review action. Supported files contain at most 5,000 positions.</p>{job?.progress.total_rows != null && <p className="small">{job.progress.processed_rows ?? job.progress.total_rows} of {job.progress.total_rows} rows checked</p>}{job?.error && <p className="error-box">{job.error}</p>}{jobError && <p className="error-box">{jobError}</p>}<div className="row">{processing && <button disabled={busy} onClick={() => { setBusy(true); void api.post(`/intel/portfolio/import-jobs/${encodeURIComponent(taskId)}/cancel`).then(() => setPollRevision(value => value + 1)).catch(e => setJobError(friendly(e))).finally(() => setBusy(false)); }}>Cancel reconciliation</button>}{job?.can_retry_dispatch && <button disabled={busy} onClick={() => { setBusy(true); void api.post(`/intel/portfolio/import-jobs/${encodeURIComponent(taskId)}/retry-dispatch`).then(() => setPollRevision(value => value + 1)).catch(e => setJobError(friendly(e))).finally(() => setBusy(false)); }}>Retry queue dispatch</button>}{job?.can_recover_interrupted && <button disabled={busy || !data?.can_import || !!asOf} onClick={() => void recoverInterrupted()}>Recover interrupted reconciliation</button>}{job?.can_finalize_cancellation && <button disabled={busy || !data?.can_import || !!asOf} onClick={() => { setBusy(true); void api.post(`/intel/portfolio/import-jobs/${encodeURIComponent(taskId)}/finalize-cancellation`).then(() => setPollRevision(value => value + 1)).catch(e => setJobError(friendly(e))).finally(() => setBusy(false)); }}>Finish interrupted cancellation</button>}<button disabled={busy} onClick={() => setPollRevision(value => value + 1)}>Refresh status</button><button disabled={busy} onClick={() => { requestKey.current = crypto.randomUUID(); setParams(previous => { const next = new URLSearchParams(previous); next.delete("portfolio_import_task"); return next; }); }}>Close task status</button></div></div>}
    {previewId && !preview && <Loading error={previewRead.error} />}
    {preview && <div className="panel stack" aria-label="Import reconciliation preview">
      <h3>Reconciliation preview · {preview.filename}</h3>
      <p className="small">Source: {preview.source_name} · Holdings effective {dt(preview.effective_at)} · Recorded {dt(preview.recorded_at)} · {preview.scope.replaceAll("_", " ")} · {preview.base_currency}</p>
      <details><summary>Reconciliation rules</summary><p className="small muted">{preview.validation.method ?? "Legacy validation version was not retained. Stage a fresh preview before acceptance."}</p></details>
      {preview.sample && <span className="badge warn">Sample inputs · retained source or Directory qualification</span>}
      <p className="small">{preview.validation_counts?.positions ?? preview.validation.positions.length} positions · Net {financialPercent(preview.validation.net_weight)} · Gross {financialPercent(preview.validation.gross_weight)}</p>
      {preview.validation.errors.length > 0 && <ul role="alert">{preview.validation.errors.map((item, index) => <li key={index}>{item.row ? `Row ${item.row}: ` : ""}{item.message}</li>)}</ul>}
      {preview.validation.warnings.length > 0 && <ul className="small muted">{preview.validation.warnings.map((item, index) => <li key={index}>{item.row ? `Row ${item.row}: ` : ""}{item.message}</li>)}</ul>}
      {!!preview.validation_page && <div className="row"><span className="small">Errors: {preview.validation_counts?.errors ?? 0} · Warnings: {preview.validation_counts?.warnings ?? 0}. Showing at most 100 of each per issue page.</span>{issueOffset > 0 && <button onClick={() => setIssueOffset(Math.max(0, issueOffset - 100))}>Previous issues</button>}{preview.validation_page.next_issue_offset != null && <button onClick={() => setIssueOffset(preview.validation_page!.next_issue_offset!)}>More issues</button>}</div>}
      <TableRegion label="Portfolio import reconciliation table"><table><thead><tr><th>Instrument</th><th>Currency</th><th>Weight</th><th>Market value</th></tr></thead><tbody>{preview.validation.positions.map(position => <tr key={position.instrument_id}><td>{position.name}<div className="small muted">{position.instrument_id}</div></td><td>{position.currency}</td><td>{financialPercent(position.weight, 3)}</td><td>{position.market_value ?? "Not supplied"}</td></tr>)}</tbody></table></TableRegion>
      {preview.validation_page && <div className="row"><span className="small">Positions {positionOffset + (preview.validation.positions.length ? 1 : 0)}–{positionOffset + preview.validation.positions.length} of {preview.validation_counts?.positions ?? preview.validation.positions.length}</span>{positionOffset > 0 && <button onClick={() => setPositionOffset(Math.max(0, positionOffset - 100))}>Previous positions</button>}{preview.validation_page.next_position_offset != null && <button onClick={() => setPositionOffset(preview.validation_page!.next_position_offset!)}>More positions</button>}</div>}
      <p className="small muted">Acceptance saves an immutable snapshot and updates holdings used in research. Review the source, coverage, and positions before accepting.</p>
      <div className="row"><button className="primary" disabled={!editable || !preview.validation.valid || preview.status === "accepted"} onClick={accept}>{busy ? "Working…" : "Accept reconciled snapshot"}</button><button disabled={busy} onClick={() => setPreviewId("")}>Close preview</button></div>
    </div>}
    {!!history.data?.items.length && <details><summary>Import history</summary><p className="small muted">History as of {dt(history.data.knowledge_cutoff)}. Recent choices are paged; accepted snapshots remain unchanged.</p><ul className="small">{history.data.items.map(item => <li key={item.id}>{item.filename} · {dt(item.effective_at)} · {item.status} · {item.validation.valid ? "Reconciled" : "Validation errors"} · {item.validation_counts?.positions ?? 0} positions<button disabled={!editable} onClick={() => { review(item.id); setMessage(""); }}>Review</button></li>)}</ul>{history.data.next_cursor && <button onClick={() => setHistoryCursor(history.data!.next_cursor!)}>Older imports</button>}{historyCursor && <button onClick={() => setHistoryCursor("")}>Newest imports</button>}</details>}{history.error && <Loading error={history.error} />}

  </div>;
}
