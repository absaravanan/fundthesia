import { SelectField, SelectOption } from "../SelectField";
import { EntityPicker } from "./EntityPicker";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api, ApiError, friendly, type Evidence } from "../../api";
import { useApp } from "../../context";
import { useModalFocus } from "../../hooks";
import { Button } from "../ui/button";

interface Quote { id: string; quote: string; unavailable?: boolean; source_title?: string; source_url?: string; requires_sharing: boolean }
export interface InsightDraft {
  id: string; version: number; status: "draft" | "submitted" | "published"; claim: string; summary: string;
  insight_type: string; entities: string[]; evidence_ids?: string[]; is_owner: boolean; owner_id: string;
  verification?: { ok: boolean; method: string; issues: unknown[] };
  matching_insights?: { id: string; revision: number; claim: string }[];
  evidence: { value: string; source_item_id?: string; source_title?: string; source_url?: string; requires_sharing: boolean }[];
  published_insight_id?: string | null; allow_evidence_sharing: boolean;
  supersedes_id?: string | null; expected_insight_revision?: number | null;
}
interface Props {
  onClose: () => void; onChange?: () => void; draft?: InsightDraft;
  conversationId?: string; messageId?: string; initialClaim?: string; evidenceIds?: string[];
  supersedesId?: string; expectedRevision?: number; initialSummary?: string; initialType?: string; initialEntities?: string[];
}

function QuoteSource({ id, source_title, source_url, referenceLabel = "Quote reference" }: Pick<Quote, "source_title" | "source_url"> & { id?: string; referenceLabel?: string }) {
  let href: string | undefined;
  try { if (source_url && ["https:", "http:"].includes(new URL(source_url).protocol)) href = source_url; } catch { /* Keep unrecognized source addresses as text. */ }
  return <div className="small muted stack gap-1 min-w-0">
    <span>{source_title ?? "Source quote"}</span>
    {source_url && (href ? <a className="break-all" href={href} target="_blank" rel="noreferrer noopener">{source_url}</a> : <span className="break-all">{source_url}</span>)}
    {id && <span>{referenceLabel}: <code className="break-all">{id}</code></span>}
  </div>;
}

async function quoteReferences(ids: string[], seen = new Set<string>(), depth = 0): Promise<string[]> {
  if (depth > 3 || seen.size > 20) return [];
  const found: string[] = [];
  for (const id of ids.slice(0, 20)) {
    if (seen.has(id)) continue;
    seen.add(id);
    try {
      const e = await api.get<Evidence>(`/intel/evidence/${encodeURIComponent(id)}`);
      if (e.kind === "quote") found.push(e.id);
      else found.push(...await quoteReferences(e.inputs ?? [], seen, depth + 1));
    } catch { /* Inaccessible references are not offered for publication. */ }
  }
  return found;
}

export function PublishInsight({ onClose, onChange, draft: initialDraft, conversationId, messageId, initialClaim = "", evidenceIds = [], supersedesId, expectedRevision, initialSummary = "", initialType = "research", initialEntities = [] }: Props) {
  const { me, readOnly: accountReadOnly, asOf } = useApp();
  const readOnly = accountReadOnly || Boolean(asOf);
  const [draft, setDraft] = useState<InsightDraft | undefined>(initialDraft);
  const [claim, setClaim] = useState(initialDraft?.claim ?? initialClaim.slice(0, 2000));
  const [summary, setSummary] = useState(initialDraft?.summary ?? initialSummary);
  const [insightType, setInsightType] = useState(initialDraft?.insight_type ?? initialType);
  const [entityIds, setEntityIds] = useState<string[]>(initialDraft?.entities ?? initialEntities);
  const [options, setOptions] = useState<{ insight_types: { id: string; name: string }[]; entities: { id: string; name: string }[] }>({ insight_types: [{ id: "research", name: "Research" }], entities: [] });
  const [selected, setSelected] = useState<string[]>(initialDraft?.evidence_ids ?? []);
  const [quotes, setQuotes] = useState<Quote[]>([]);
  const [retainedQuotes, setRetainedQuotes] = useState<Record<string, Quote>>(() => Object.fromEntries(
    (initialDraft?.evidence_ids ?? []).flatMap((id, index) => {
      const e = initialDraft?.evidence[index];
      return e ? [[id, { id, quote: e.value, source_title: e.source_title, source_url: e.source_url, requires_sharing: e.requires_sharing }]] : [];
    })));
  const [searching, setSearching] = useState(false);
  const [query, setQuery] = useState("");
  const [dirty, setDirty] = useState(!initialDraft);
  const [saved, setSaved] = useState(Boolean(initialDraft));
  useEffect(() => { if (dirty) setSaved(false); }, [dirty]);
  const [sharing, setSharing] = useState(false);
  const [reviewRequired, setReviewRequired] = useState<boolean | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [published, setPublished] = useState(initialDraft?.published_insight_id ?? null);
  const requestId = useRef(crypto.randomUUID());
  const inFlight = useRef(false);
  const touched = useRef(false);
  const modal = useRef<HTMLDivElement>(null);
  const dismiss = () => { if (!inFlight.current) onClose(); };
  useModalFocus(modal, true, dismiss);
  const owner = draft?.is_owner ?? true;
  const correctionId = draft?.supersedes_id ?? supersedesId;
  const correctionRevision = draft?.expected_insight_revision ?? expectedRevision;
  const editable = !readOnly && owner && (!draft || draft.status === "draft");
  const requiresSharing = draft?.evidence.some((e) => e.requires_sharing) ?? false;

  useEffect(() => {
    let live = true;
    api.get<{ settings: { publication: { review_required: boolean } } }>(`/workspaces/${encodeURIComponent(me?.workspace_id ?? "frontier")}/configuration`)
      .then((r) => { if (live) setReviewRequired(r.settings.publication.review_required); })
      .catch((e) => { if (live) setError(friendly(e)); });
    api.get<typeof options>("/intel/drafts/configuration/options").then((r) => {
      if (!live) return;
      const available = r.insight_types?.length ? r.insight_types : [{ id: "research", name: "Research" }];
      setOptions({ insight_types: available, entities: r.entities ?? [] });
      if (!initialDraft && !available.some((t) => t.id === insightType)) setInsightType(available[0].id);
    }).catch((e) => { if (live) setError(friendly(e)); });
    if (!initialDraft && evidenceIds.length) quoteReferences(evidenceIds).then((ids) => { if (live && !touched.current) setSelected([...new Set(ids)]); });
    return () => { live = false; };
  }, []);

  useEffect(() => {
    if (!editable || published) return;
    let live = true;
    setQuotes([]); setSearching(true);
    const timeout = setTimeout(() => api.get<Quote[]>(`/intel/drafts/evidence/search?q=${encodeURIComponent(query)}`)
      .then((r) => { if (live) { setQuotes(r); setRetainedQuotes((old) => ({ ...old, ...Object.fromEntries(r.map((q) => [q.id, q])) })); } }).catch((e) => { if (live) setError(friendly(e)); }).finally(() => { if (live) setSearching(false); }), 150);
    return () => { live = false; clearTimeout(timeout); };
  }, [query, editable, published]);

  useEffect(() => {
    if (!editable) return;
    let live = true;
    const missing = selected.filter((id) => !retainedQuotes[id]);
    if (!missing.length) return;
    Promise.all(missing.map(async (id): Promise<Quote> => {
      try {
        const e = await api.get<Evidence>(`/intel/evidence/${encodeURIComponent(id)}`);
        if (e.kind !== "quote" || typeof e.value !== "string") throw new Error("Not a source quote");
        return { id, quote: e.value, source_title: e.source?.title, source_url: e.source?.url ?? e.url ?? undefined, requires_sharing: false };
      } catch { return { id, quote: "Unavailable selected quote", requires_sharing: false, unavailable: true }; }
    })).then((found) => { if (live) setRetainedQuotes((old) => ({ ...Object.fromEntries(found.map((q) => [q.id, q])), ...old })); });
    return () => { live = false; };
  }, [selected, editable, retainedQuotes]);
  const selectedQuotes = selected.map((id) => retainedQuotes[id] ?? { id, quote: "Loading selected quote…", requires_sharing: false });
  const matchingQuotes = quotes.filter((q) => !selected.includes(q.id));
  function quoteChoice(q: Quote) {
    return <div key={q.id} className="card small stack gap-2">
      <label className="row items-start"><input type="checkbox" aria-label={`Select quote: ${q.quote} · ${q.source_url ?? q.source_title ?? "Source quote"} · ${q.id}`} checked={selected.includes(q.id)} onChange={(e) => select(q.id, e.target.checked)} disabled={pending} /><span className="min-w-0">{q.quote}<span className="muted block">{q.unavailable ? "Remove this quote or restore its source before verification." : q.requires_sharing ? "Private supporting quote" : "Supporting quote"}</span></span></label>
      <QuoteSource id={q.id} source_title={q.source_title} source_url={q.source_url} />
    </div>;
  }

  async function save(): Promise<InsightDraft> {
    if (draft && !dirty) return draft;
    const body = { claim, summary, insight_type: insightType, entities: entityIds, evidence_ids: selected,
      supersedes_id: draft?.supersedes_id ?? supersedesId ?? null, expected_insight_revision: draft?.expected_insight_revision ?? expectedRevision ?? null };
    const next = draft ? await api.put<InsightDraft>(`/intel/drafts/${draft.id}`, { ...body, expected_version: draft.version })
      : await api.post<InsightDraft>("/intel/drafts", { ...body, conversation_id: conversationId ?? null, message_id: messageId ?? null });
    setDraft(next); setDirty(false); setSaved(true); onChange?.();
    return next;
  }

  async function run(action: () => Promise<void>) {
    if (inFlight.current || readOnly) return;
    inFlight.current = true; setPending(true); setError("");
    try { await action(); } catch (e) { setError(friendly(e)); setConflict(e instanceof ApiError && e.status === 409); }
    finally { inFlight.current = false; setPending(false); }
  }
  const reload = () => run(async () => {
    if (!draft || dirty) return;
    const next = await api.get<InsightDraft>(`/intel/drafts/${encodeURIComponent(draft.id)}`);
    setDraft(next); setClaim(next.claim); setSummary(next.summary); setInsightType(next.insight_type);
    setEntityIds(next.entities); setSelected(next.evidence_ids ?? []);
    setRetainedQuotes(Object.fromEntries((next.evidence_ids ?? []).flatMap((id, index) => {
      const evidence = next.evidence[index];
      return evidence ? [[id, { id, quote: evidence.value, source_title: evidence.source_title, source_url: evidence.source_url, requires_sharing: evidence.requires_sharing }]] : [];
    })));
    setDirty(false); setSaved(true); setSharing(false); setPublished(next.published_insight_id ?? null);
    setConflict(false); requestId.current = crypto.randomUUID(); onChange?.();
  });
  const verify = () => run(async () => {
    const current = await save();
    const next = await api.post<InsightDraft>(`/intel/drafts/${current.id}/verify`, { expected_version: current.version });
    setDraft(next); onChange?.();
  });
  const finish = () => run(async () => {
    if (!draft || dirty || !draft.verification?.ok) return;
    if (owner && reviewRequired) {
      setDraft(await api.post<InsightDraft>(`/intel/drafts/${draft.id}/submit`, { expected_version: draft.version, confirm_review_sharing: true, share_selected_evidence: sharing }));
    } else {
      const result = await api.post<{ insight_id: string }>(`/intel/drafts/${draft.id}/publish`, { expected_version: draft.version, request_id: requestId.current,
        confirm_workspace_publication: true, share_selected_evidence: sharing });
      setPublished(result.insight_id);
    }
    onChange?.();
  });
  const withdraw = () => run(async () => {
    if (!draft) return;
    setDraft(await api.post<InsightDraft>(`/intel/drafts/${draft.id}/withdraw`, { expected_version: draft.version }));
    setSharing(false); onChange?.();
  });
  const select = (id: string, checked: boolean) => {
    touched.current = true; setDirty(true); setSharing(false);
    setSelected((old) => checked ? [...new Set([...old, id])] : old.filter((x) => x !== id));
  };
  const canFinish = !!draft?.verification?.ok && !dirty && reviewRequired !== null && !pending && !readOnly
    && (!owner || !requiresSharing || sharing) && !(owner && draft.status === "submitted") && !draft?.matching_insights?.length;

  return <>
    <div className="drawer-overlay" onClick={dismiss} />
    <div ref={modal} role="dialog" aria-modal="true" aria-label={owner ? "Prepare a finding" : "Review an insight"} className="drawer" style={{ width: "min(720px, 95vw)" }} data-modal-open>
      <div className="row between drawer-header"><h2>{owner ? "Prepare a finding" : "Review selected insight"}</h2><Button variant="ghost" onClick={dismiss} disabled={pending}>Close</Button></div>
      <div className="stack">
        <p className="small muted">{published ? "This insight is shared with the workspace." : draft?.status === "submitted" ? "The selected draft and evidence are shared with authorized reviewers. The source chat remains private." : "This draft is private. Publishing shares only the selected insight and supporting evidence; your chat stays private."}</p>
        {!published && <p className="small muted">Prepare → Verify → Submit for review when required → Publish. Saving keeps the draft private.</p>}
        {!published && correctionId && <div className="banner"><strong>Correction to revision {correctionRevision}.</strong> Publishing replaces the current insight and preserves its earlier revision in history. <Link to={`/intel/insight/${encodeURIComponent(correctionId)}`} onClick={(event) => { if (inFlight.current) event.preventDefault(); else onClose(); }}>View original insight →</Link></div>}
        {error && <div role="alert" className="error-box">{error}</div>}
        {conflict && draft && <div className="stack gap-2"><Button variant="outline" onClick={reload} disabled={pending || dirty || readOnly}>Reload saved draft</Button>{dirty && <p className="small muted">Your unsaved edits are preserved. Close and reopen the draft when you are ready to discard them and load the saved version.</p>}</div>}
        {published ? <div className="banner"><Link to={`/intel/insight/${published}`} onClick={onClose}>Open shared insight →</Link></div> : <>
          <label className="stack small">Claim<textarea aria-label="Insight claim" value={claim} onChange={(e) => { setClaim(e.target.value); setDirty(true); }} maxLength={2000} rows={4} disabled={!editable || pending} /></label>
          <label className="stack small">Summary (optional)<textarea aria-label="Insight summary" value={summary} onChange={(e) => { setSummary(e.target.value); setDirty(true); }} maxLength={6000} rows={3} disabled={!editable || pending} /></label>
          <label className="stack small">Insight type<SelectField aria-label="Insight type" value={insightType} onValueChange={selectedValue => { setInsightType(selectedValue); setDirty(true); }} disabled={!editable || pending}>{options.insight_types.map((t) => <SelectOption key={t.id} value={t.id}>{t.name}</SelectOption>)}</SelectField></label>
          {editable && options.entities.length > 0 && <div className="stack small"><span>Related entities (optional)</span><EntityPicker options={options.entities} value={entityIds} onChange={(ids) => { setEntityIds(ids); setDirty(true); }} disabled={pending} /></div>}
          {editable ? <section className="stack">
            <h3>Supporting evidence</h3>
            <input aria-label="Search supporting evidence" placeholder="Search source quotes…" value={query} onChange={(e) => setQuery(e.target.value)} />
            {selectedQuotes.length > 0 && <div className="stack"><h4>Selected quotes</h4>{selectedQuotes.map(quoteChoice)}</div>}
            {searching ? <p className="small muted" role="status">Searching source quotes…</p> : !matchingQuotes.length && <p className="small muted">{quotes.length ? "All matching quotes are selected." : selected.length ? "No additional matching source quotes." : "No matching source quotes. Add research sources before publishing."}</p>}
            {matchingQuotes.map(quoteChoice)}
            <p className="small muted">{selected.length} {selected.length === 1 ? "quote" : "quotes"} selected. Verification checks both the claim and summary.</p>
          </section> : <section className="stack"><h3>Selected supporting evidence</h3>{draft?.evidence.map((q, i) => <blockquote key={draft.evidence_ids?.[i] ?? i} className="card small stack gap-2"><span>{q.value}</span><QuoteSource id={draft.evidence_ids?.[i] ?? q.source_item_id} referenceLabel={draft.evidence_ids?.[i] ? "Quote reference" : "Source reference"} source_title={q.source_title} source_url={q.source_url} /></blockquote>)}</section>}
          {editable && saved && !dirty && <p className="small muted" role="status">Private draft saved.</p>}
          {!dirty && Boolean(draft?.matching_insights?.length) && <section className="banner stack gap-2"><h3>This finding is already shared</h3><p className="small">Link this draft to the existing published insight. This shares no additional quotes or chat content and creates no duplicate feed item.</p>{draft!.matching_insights!.map((match) => <div className="stack" key={match.id}><Link to={`/intel/insight/${encodeURIComponent(match.id)}`} onClick={onClose}>{match.claim} · revision {match.revision}</Link><Button variant="outline" disabled={pending || readOnly || (owner && draft?.status === "submitted")} onClick={() => run(async () => {
            const result = await api.post<{ insight_id: string }>(`/intel/drafts/${draft!.id}/publish`, { expected_version: draft!.version, request_id: requestId.current, confirm_workspace_publication: true, link_existing_insight_id: match.id, expected_shared_revision: match.revision });
            setPublished(result.insight_id); onChange?.();
          })}>Link to existing shared insight</Button></div>)}</section>}
          {draft?.verification && !dirty && <div className={draft.verification.ok ? "banner" : "error-box"} role="status">
            {draft.verification.ok ? "Verified against the selected evidence." : "Verification did not pass. Revise the draft or its supporting evidence."}
            {!draft.verification.ok && <pre className="small whitespace-pre-wrap">{JSON.stringify(draft.verification.issues, null, 2)}</pre>}
          </div>}
          {requiresSharing && owner && <label className="row small"><input type="checkbox" checked={sharing} onChange={(e) => setSharing(e.target.checked)} disabled={pending || !editable} />I approve sharing the selected supporting quotes with the workspace when this insight is published.</label>}
          {requiresSharing && !owner && <p className="small muted">The creator approved sharing these selected quotes upon publication.</p>}
          {owner && draft?.status === "submitted" ? <Button variant="outline" onClick={withdraw} disabled={pending || readOnly}>Withdraw from review</Button> : <div className="row flex-wrap drawer-actions">
            {editable && <><Button variant="outline" disabled={pending || readOnly || claim.trim().length < 12} onClick={() => run(async () => { await save(); })}>Save private draft</Button>
              <Button variant="outline" disabled={pending || readOnly || !selected.length || claim.trim().length < 12} onClick={verify}>Verify selected insight</Button></>}
            <Button disabled={!canFinish} onClick={finish}>{owner ? reviewRequired ? "Submit selected insight for review" : "Publish to workspace" : "Approve and publish to workspace"}</Button>
          </div>}
        </>}
      </div>
    </div>
  </>;
}
