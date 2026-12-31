import { useRef, useState, type FormEvent } from "react";
import { api, ApiError, friendly } from "../../api";
import { useApi } from "../../hooks";
import { TableRegion } from "../ui";
import { useApp } from "../../context";
import { EvidenceSelection } from "./EvidenceSelection";
import { shiftDecimal } from "./decimal";
import { financialPercent, type PortfolioSnapshot } from "./types";
import type { InvestmentReferences, InvestmentRevision, ReviewKind } from "./reviewTypes";

interface ExpectationOption { id: string; thesis_id: string | null; metric_id: string; value: { value: string; unit: string }; period: { end: string } }
const actions = ["initiate", "add", "trim", "hold", "exit", "hedge_review", "no_action"];

export function InvestmentRevisionEditor({ kind, fundId, thesisId, instrumentId, initial, onSaved, onClose }: {
  kind: ReviewKind; fundId?: string; thesisId?: string; instrumentId?: string;
  initial?: InvestmentRevision; onSaved: () => void; onClose: () => void;
}) {
  const references = useApi<InvestmentReferences>("/intel/investments/references");
  const { workspaceChange } = useApp();
  const [fund, setFund] = useState(initial?.fund_id ?? fundId ?? "");
  const [thesis, setThesis] = useState(initial?.thesis_id ?? thesisId ?? "");
  const [instrument, setInstrument] = useState(initial?.instrument_id ?? instrumentId ?? "");
  const [title, setTitle] = useState(initial?.title ?? "");
  const [rationale, setRationale] = useState(initial?.rationale ?? "");
  const [due, setDue] = useState((initial?.review_due_at ?? new Date(Date.now() + 7 * 86400000).toISOString()).slice(0, 10));
  const [evidence, setEvidence] = useState(initial?.evidence_ids ?? []);
  const [statement, setStatement] = useState(initial?.statement ?? "");
  const [importance, setImportance] = useState(initial?.importance ?? "medium");
  const [invalidation, setInvalidation] = useState(initial?.invalidation ?? "");
  const [expectation, setExpectation] = useState(initial?.expectation_id ?? "");
  const [eventEnabled, setEventEnabled] = useState(!!initial?.event_expectation);
  const [eventSubject, setEventSubject] = useState(initial?.event_expectation?.entity_id ?? instrumentId ?? "");
  const [eventKey, setEventKey] = useState(initial?.event_expectation?.event_key ?? "");
  const [eventStatus, setEventStatus] = useState(initial?.event_expectation?.expected_status ?? "occurred");
  const [eventDeadline, setEventDeadline] = useState(() => { const raw = initial?.event_expectation?.not_after; if (!raw) return ""; const date = new Date(raw); return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16); });
  const [conviction, setConviction] = useState(initial?.conviction ?? "");
  const [snapshotId, setSnapshotId] = useState(initial?.snapshot_id ?? "");
  const [action, setAction] = useState(initial?.action ?? "no_action");
  const [weight, setWeight] = useState(initial?.proposed_weight === null || initial?.proposed_weight === undefined ? "" : shiftDecimal(initial.proposed_weight, 2));
  const [alternatives, setAlternatives] = useState(initial?.alternatives?.join("\n") ?? "");
  const [risks, setRisks] = useState(initial?.risks?.join("\n") ?? "");
  const [outcome, setOutcome] = useState(initial?.expected_outcome ?? "");
  const [error, setError] = useState("");
  const [baseRevision, setBaseRevision] = useState(initial?.id ?? null);
  const [conflict, setConflict] = useState(false);
  const latest = useApi<InvestmentRevision[]>(conflict && initial ? `/intel/investments/revisions?${new URLSearchParams({ kind, record_id: initial.record_id, current_only: "true", fund_id: initial.fund_id })}` : null);
  const latestRevision = latest.data?.[0];
  const conflicts: [string, unknown, unknown][] = latestRevision ? [
    ["Title", latestRevision.title, title], ["Rationale", latestRevision.rationale, rationale],
    ["Review due", latestRevision.review_due_at, `${due}T17:00:00Z`], ["Evidence", latestRevision.evidence_ids, evidence],
    ...(kind === "assumption" ? [
      ["Statement", latestRevision.statement, statement], ["Importance", latestRevision.importance, importance],
      ["Invalidating evidence", latestRevision.invalidation, invalidation], ["Conviction", latestRevision.conviction, conviction || null],
      ["Financial expectation", latestRevision.expectation_id, eventEnabled ? null : expectation || null],
      ["Event expectation", latestRevision.event_expectation, eventEnabled ? { entity_id: eventSubject, event_key: eventKey, expected_status: eventStatus, not_after: eventDeadline && Number.isFinite(Date.parse(eventDeadline)) ? new Date(eventDeadline).toISOString() : eventDeadline } : null],
    ] : [
      ["Accepted snapshot", latestRevision.snapshot_id, snapshotId || null], ["Action", latestRevision.action, action],
      ["Proposed weight (fraction)", latestRevision.proposed_weight, weight.trim() && /^-?\d+(\.\d+)?$/.test(weight.trim()) ? shiftDecimal(weight, -2) : weight || null],
      ["Alternatives", latestRevision.alternatives, alternatives.split("\n").map(line => line.trim()).filter(Boolean)],
      ["Risks", latestRevision.risks, risks.split("\n").map(line => line.trim()).filter(Boolean)],
      ["Expected outcome", latestRevision.expected_outcome, outcome],
    ]) as [string, unknown, unknown][],
  ] : [];
  const describe = (value: unknown) => value === null || value === undefined || value === "" ? "Not set" : typeof value === "string" ? value : JSON.stringify(value);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const requestKey = useRef(crypto.randomUUID());
  const snapshots = useApi<PortfolioSnapshot[]>(kind === "decision" && fund ? `/intel/portfolio/snapshots?fund_id=${encodeURIComponent(fund)}` : null);
  const expectations = useApi<ExpectationOption[]>(kind === "assumption" && fund ? `/intel/investments/expectations?fund_id=${encodeURIComponent(fund)}` : null);
  const selectedSnapshotId = snapshotId || snapshots.data?.[0]?.id || "";
  const selectedSnapshot = snapshots.data?.find(snapshot => snapshot.id === selectedSnapshotId);
  const chosenPosition = selectedSnapshot?.positions.find(position => position.instrument_id === instrument);
  const disabled = busy || Boolean(workspaceChange) || conflict;
  async function save(event: FormEvent) {
    event.preventDefault(); if (inFlight.current || disabled) return;
    inFlight.current = true; setBusy(true); setError("");
    const base = { title, fund_id: fund, rationale, evidence_ids: evidence, review_due_at: `${due}T17:00:00Z`, previous_id: baseRevision, idempotency_key: requestKey.current };
    try {
      if (kind === "assumption") await api.post("/intel/investments/assumptions", { ...base, thesis_id: thesis, statement, importance, invalidation, expectation_id: eventEnabled ? null : expectation || null, ...(eventEnabled ? { event_expectation: { entity_id: eventSubject, event_key: eventKey, expected_status: eventStatus, not_after: new Date(String(new FormData(event.currentTarget as HTMLFormElement).get("event_deadline"))).toISOString() } } : {}), conviction: conviction || null });
      else {
        // Weights are entered as percent; convert the decimal string without
        // using binary floating-point arithmetic for the authoritative request.
        let proposed: string | null = null;
        if (weight.trim()) {
          const match = /^(-?)(\d+)(?:\.(\d{1,10}))?$/.exec(weight.trim());
          if (!match) throw new Error("Proposed weight must be a decimal percentage with at most ten decimal places.");
          proposed = shiftDecimal(weight, -2);
        }
        await api.post("/intel/investments/decisions", { ...base, snapshot_id: selectedSnapshotId, instrument_id: instrument || null, thesis_id: thesis || null, action, proposed_weight: proposed, alternatives: alternatives.split("\n").map(line => line.trim()).filter(Boolean), risks: risks.split("\n").map(line => line.trim()).filter(Boolean), expected_outcome: outcome });
      }
      onSaved();
    } catch (e) { setError(friendly(e)); if (initial && e instanceof ApiError && e.status === 409) { setConflict(true); latest.reload(); } }
    finally { inFlight.current = false; setBusy(false); }
  }
  return <form className="panel stack" onSubmit={save} aria-label={kind === "assumption" ? "Investment assumption editor" : "Investment decision editor"}>
    <div className="row between"><h3>{initial ? "Create a new revision" : kind === "assumption" ? "New private thesis assumption" : "Record a private investment decision"}</h3><button type="button" disabled={busy} onClick={onClose}>Close</button></div>
    {conflict && <section className="stack card" aria-label="Revision conflict review">
      <h4>A newer save may have changed this record</h4><p>Your unsaved edits remain in the form. Compare them with the latest permitted revision, edit your draft as needed, then explicitly choose the new base. Nothing is merged or saved automatically.</p>
      <button type="button" disabled={busy || latest.loading} onClick={latest.reload}>Reload latest revision</button>
      {latest.loading && <p role="status">Loading latest revision…</p>}{latest.error && <p role="alert">{latest.error}</p>}
      {latestRevision && <><p className="small">Latest revision recorded {latestRevision.recorded_at}.</p><TableRegion label="Latest revision and unsaved draft comparison"><table><thead><tr><th>Field</th><th>Latest saved revision</th><th>Your unsaved draft</th></tr></thead><tbody>{conflicts.map(([label, saved, draft]) => <tr key={label}><th scope="row">{label}</th><td style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{describe(saved)}</td><td style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{describe(draft)}</td></tr>)}</tbody></table></TableRegion></>}
      {latest.data && (!latestRevision || latestRevision.id === baseRevision) && <p role="alert">No newer permitted revision is available. Your draft is retained; resolve the reported conflict before saving.</p>}
      <button type="button" disabled={busy || latest.loading || !latestRevision || latestRevision.id === baseRevision} onClick={() => { if (!latestRevision) return; setBaseRevision(latestRevision.id); requestKey.current = crypto.randomUUID(); setConflict(false); setError(""); }}>Use latest revision as base and keep my edits</button>
    </section>}
    <p className="small muted">Saving keeps this revision private. A new revision withdraws any pending review of the version it replaces. Sharing requires a separate preview and consent.</p>
    {error && <p role="alert" className="error-box">{error}</p>}{references.error && <p role="alert">{references.error}</p>}{workspaceChange && <p role="alert">Workspace configuration changed. Your draft is preserved; reload the configuration before saving.</p>}
    <fieldset disabled={busy || Boolean(workspaceChange)} className="stack border-0 p-0 m-0 min-w-0">
      <div className="row" style={{ flexWrap: "wrap", gap: 12 }}><label>Fund<select required value={fund} disabled={Boolean(initial || fundId)} onChange={e => { setFund(e.target.value); setExpectation(""); setSnapshotId(""); }}>{!fund && <option value="">Choose a fund</option>}{references.data?.funds.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label>{kind === "assumption" ? "Thesis" : "Related thesis, optional"}<select required={kind === "assumption"} value={thesis} disabled={Boolean(initial || thesisId)} onChange={e => { setThesis(e.target.value); setExpectation(""); }}><option value="">{kind === "assumption" ? "Choose a thesis" : "No thesis selected"}</option>{references.data?.theses.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label>Review date<input type="date" required value={due} onChange={e => setDue(e.target.value)} /></label></div>
      <label>Title<input required minLength={3} maxLength={200} value={title} onChange={e => setTitle(e.target.value)} /></label>
      {kind === "assumption" ? <>
        <label>Assumption<textarea required minLength={10} maxLength={5000} rows={3} value={statement} onChange={e => setStatement(e.target.value)} /></label>
        <div className="row" style={{ flexWrap: "wrap", gap: 12 }}><label>Importance<select value={importance} onChange={e => setImportance(e.target.value)}>{["critical", "high", "medium", "low"].map(value => <option key={value} value={value}>{value}</option>)}</select></label><label>Analyst conviction, optional<select value={conviction} onChange={e => setConviction(e.target.value)}><option value="">No conviction change</option>{["high", "medium", "low"].map(value => <option key={value} value={value}>{value}</option>)}</select></label></div>
        <label>What would invalidate this assumption?<textarea required minLength={10} maxLength={5000} rows={2} value={invalidation} onChange={e => setInvalidation(e.target.value)} /></label>
        <label>Link one of your financial expectations, optional<select disabled={eventEnabled} value={expectation} onChange={e => setExpectation(e.target.value)}><option value="">No financial expectation selected</option>{expectations.data?.filter(item => !item.thesis_id || item.thesis_id === thesis).map(item => <option key={item.id} value={item.id}>{item.metric_id} · {item.period.end} · {item.value.value} {item.value.unit}</option>)}</select></label>{expectations.error && <p role="alert">{expectations.error}</p>}
        <label><input type="checkbox" checked={eventEnabled} onChange={e => { setEventEnabled(e.target.checked); if (e.target.checked) setExpectation(""); }} />Use a structured event expectation</label>
        {eventEnabled && <div className="card stack"><label>Event subject<select required value={eventSubject} onChange={e => setEventSubject(e.target.value)}><option value="">Choose subject</option>{references.data?.subjects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Event key<input required pattern="[a-z][a-z0-9_-]{0,99}" maxLength={100} value={eventKey} onChange={e => setEventKey(e.target.value)} /></label><label>Expected event status<select value={eventStatus} onChange={e => setEventStatus(e.target.value as typeof eventStatus)}>{["announced", "occurred", "delayed", "cancelled"].map(value => <option key={value} value={value}>{value}</option>)}</select></label><label>Status effective no later than<input required name="event_deadline" type="datetime-local" value={eventDeadline} onChange={e => setEventDeadline(e.target.value)} /></label><p className="small muted">This is a declared analyst assumption. After independent approval, a linked monitor can compare cited event statuses. Missing evidence stays unknown after the deadline; it does not prove failure.</p></div>}
        <p className="small muted">Conviction is your judgment, with the rationale below. Evidence activity counts do not determine it.</p>
      </> : <>
        <label>Accepted holdings snapshot<select required value={selectedSnapshotId} onChange={e => setSnapshotId(e.target.value)}><option value="">Choose an accepted snapshot</option>{initial?.snapshot_id && !snapshots.data?.some(item => item.id === initial.snapshot_id) && <option value={initial.snapshot_id}>Original snapshot from this decision</option>}{snapshots.data?.map(item => <option key={item.id} value={item.id}>{item.effective_at.slice(0, 10)} · {item.source_name} · {item.coverage.holdings_scope.replaceAll("_", " ")}</option>)}</select></label>
        {snapshots.error && <p role="alert">{snapshots.error}</p>}{fund && snapshots.data?.length === 0 && <p className="small muted">Accept a reconciled portfolio snapshot in Sources & integrations before recording a decision.</p>}
        <label>Instrument, optional<select value={instrument} disabled={Boolean(initial || instrumentId)} onChange={e => setInstrument(e.target.value)}><option value="">Portfolio or thesis decision</option>{references.data?.instruments.map(item => <option key={item.id} value={item.id}>{item.name}{item.ticker ? ` (${item.ticker})` : ""}</option>)}</select></label>
        <div className="row" style={{ flexWrap: "wrap", gap: 12 }}><label>Decision<select value={action} onChange={e => setAction(e.target.value)}>{actions.map(value => <option key={value} value={value}>{value.replaceAll("_", " ")}</option>)}</select></label><label>Hypothetical proposed weight %, optional<input inputMode="decimal" value={weight} onChange={e => setWeight(e.target.value)} /></label></div>
        {instrument && selectedSnapshot && <p className="small muted">Current disclosed weight: {chosenPosition ? financialPercent(chosenPosition.weight) : selectedSnapshot.coverage.holdings_scope === "complete_snapshot" ? "0%" : "Unknown in this partial disclosure"}.</p>}
        {selectedSnapshot?.coverage.sample_inputs && <span className="badge warn">Sample holdings inputs</span>}
        <p className="small muted">This records a research decision. A proposed weight is hypothetical and does not place or approve an order.</p>
        <label>Alternatives considered, one per line<textarea required rows={2} maxLength={20000} value={alternatives} onChange={e => setAlternatives(e.target.value)} /></label>
        <label>Risks, one per line<textarea required rows={2} maxLength={20000} value={risks} onChange={e => setRisks(e.target.value)} /></label>
        <label>Expected outcome and how you will review it<textarea required minLength={10} maxLength={5000} rows={3} value={outcome} onChange={e => setOutcome(e.target.value)} /></label>
      </>}
      <label>Rationale{kind === "assumption" && conviction ? " for the assumption and conviction" : ""}<textarea required minLength={20} maxLength={10000} rows={4} value={rationale} onChange={e => setRationale(e.target.value)} /></label>
      <EvidenceSelection value={evidence} onChange={setEvidence} disabled={busy || Boolean(workspaceChange)} />
      <div className="row"><button type="submit" className="primary" disabled={disabled || !fund || (kind === "assumption" ? !thesis : !selectedSnapshotId)}>{busy ? "Saving…" : initial ? "Save new private revision" : "Save private revision"}</button><button type="button" disabled={busy} onClick={onClose}>Cancel</button></div>
    </fieldset>
  </form>;
}
