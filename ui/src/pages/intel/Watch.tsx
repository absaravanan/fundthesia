import { MonitoringSummary } from "../../components/intel/MonitoringSummary";
import { SelectField, SelectOption } from "../../components/SelectField";
import { LegacyFollowUpAssignment } from "../../components/investments/LegacyFollowUpAssignment";
import { StructuredMonitoring } from "../../components/investments/StructuredMonitoring";
import { EntityPicker } from "../../components/intel/EntityPicker";
import { readableName, isSample } from "../../product";
import { viewLabel } from "../../workspace";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, friendly } from "../../api";
import { CitedText } from "../../components/intel/CitationChip";
import { StatusTag } from "../../components/intel/CruxRow";
import { WatchHistoryNotice } from "../../components/intel/WatchHistoryNotice";
import { Empty, Loading, PageHead, Section } from "../../components/ui";
import { useApp } from "../../context";
import { arr, day, obj, str } from "../../format";
import { useAction, useApi } from "../../hooks";

interface W {
  id: string; revision?: string; kind?: string; text?: string; status?: string; rule?: unknown; owner?: string | null; due_at?: string | null;
  insight?: string | { id?: string; claim?: string } | null; matched?: { id?: string; claim?: string; evidence?: unknown } | null;
}
const STATUSES = ["open", "confirmed", "refuted", "expired", "closed"];
interface WatchPage { items: W[]; history_unavailable: number }

function WatchDueDate({ value, disabled, save }: { value: string; disabled: boolean; save: (value: string) => Promise<boolean> }) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  return <input type="date" value={draft} aria-label="Due date" disabled={disabled}
    onInput={(event) => setDraft(event.currentTarget.value)}
    onChange={(event) => setDraft(event.target.value)}
    onBlur={async () => { if (draft !== value && !await save(draft)) setDraft(value); }} />;
}

function NewRule({ onDone }: { onDone: () => void }) {
  const act = useAction();
  const { readOnly, asOf } = useApp();
  const [params] = useSearchParams();
  const [text, setText] = useState(params.get("text") ?? "");
  const followUp = params.get("create") === "follow-up";
  const [followUpKind, setFollowUpKind] = useState("crux");
  const [due, setDue] = useState("");
  const [entities, setEntities] = useState<string[]>(() => params.get("entity") ? [params.get("entity")!] : []);
  const { configuration } = useApp();
  const genericDirectory = configuration?.navigation.some((view) => view.capability === "entities");
  const directory = useApi<{ entities?: { id: string; name: string }[] } | { id: string; name: string }[]>(genericDirectory ? "/intel/entities" : null);
  const options = Array.isArray(directory.data) ? directory.data : directory.data?.entities ?? [];
  const [keywords, setKeywords] = useState("");
  const matchingKeywords = keywords.trim() ? keywords.split(",").map((word) => word.trim()).filter(Boolean) : text.toLowerCase().split(/\s+/).filter((word) => word.length > 4).slice(0, 6);
  const sending = useRef(false);
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (sending.current || readOnly || asOf || !text.trim() || (!followUp && !matchingKeywords.length && !entities.length)) return;
    sending.current = true; setBusy(true);
    try {
      const rule: Record<string, unknown> = {};
      if (entities.length) rule.entities = entities;
      if (matchingKeywords.length) rule.keywords = matchingKeywords;
      const r = await act(() => api.post("/intel/watch", { text, kind: followUp ? followUpKind : "rule", due_at: due || undefined, rule: Object.keys(rule).length ? rule : undefined }), "Watch rule created");
      if (r !== undefined) { setText(""); setDue(""); setEntities([]); setKeywords(""); onDone(); }
    } finally { sending.current = false; setBusy(false); }
  };
  return (
    <Section title={followUp ? "Create a private follow-up" : "Create a personal finding monitor"}>
      {followUp && <label>Follow-up type<SelectField value={followUpKind} onValueChange={setFollowUpKind}><SelectOption value="crux">Open question</SelectOption><SelectOption value="catalyst">Milestone</SelectOption></SelectField></label>}
      <p className="small muted">Checks newly published findings hourly while workspace monitoring is running. Your question names the monitor; matching uses the subjects and keywords below, rather than interpreting the question.</p>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); if (text.trim()) submit(); }}>
        <fieldset disabled={busy} className="stack border-0 p-0 m-0 min-w-0">
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Condition to watch for in new evidence" aria-label="Condition" />
          <div className="row">
            {genericDirectory && <EntityPicker options={options} value={entities} onChange={setEntities} disabled={busy} />}
            {directory.error && <span className="small muted">Directory could not load. You can monitor keywords or retry by reopening this page.</span>}
            <input value={keywords} onChange={(e) => setKeywords(e.target.value)} placeholder="Keywords, separated by commas" aria-label="Keywords" className="grow" />
            <label className="row small muted" style={{ gap: 4 }}>due <input type="date" value={due} onInput={(e) => setDue(e.currentTarget.value)} onChange={(e) => setDue(e.target.value)} aria-label="Due date" /></label>
            <button type="submit" className="primary" disabled={busy || readOnly || Boolean(asOf) || !text.trim() || (!followUp && !matchingKeywords.length && !entities.length)}>{busy ? "Creating…" : "Create"}</button>
          </div>
          <div className="small muted" role="status">{matchingKeywords.length ? <>Matches at least {Math.max(1, Math.floor(matchingKeywords.length / 3))} of these keywords in a new finding: {matchingKeywords.join(", ")}.{entities.length > 0 && <> The finding must also mention at least one selected subject.</>}</> : entities.length ? "Matches a new finding about at least one selected subject." : "Add keywords or a longer description to define what will match."} A match is an alert to review, not proof that the question is answered.</div>
        </fieldset>
      </form>
    </Section>
  );
}

export default function Watch() {
  const [params, setParams] = useSearchParams();
  const { configuration } = useApp();
  const structured = configuration?.navigation.some(view => view.capability === "portfolio");
  const [choosing, setChoosing] = useState(false);
  const { readOnly, asOf } = useApp();
  const view = params.has("watch_id") || params.has("create") || params.get("view") === "findings" ? "findings" : structured && (params.has("monitor_id") || params.has("new_condition") || params.has("assumption_id") || params.get("view") === "conditions") ? "conditions" : "all";
  function choose(kind: string) { setParams(previous => { const next = new URLSearchParams(previous); next.set("view", kind === "condition" ? "conditions" : "findings"); next.delete("monitor_id"); next.delete("watch_id"); if (kind === "condition") { next.set("new_condition", "1"); next.delete("create"); } else next.set("create", kind); return next; }); setChoosing(false); }
  return <div className="stack"><PageHead title={viewLabel(configuration, "watch", "Monitoring")} sub="Conditions, finding matches and follow-ups, with their evidence and privacy preserved." right={<button disabled={readOnly || Boolean(asOf)} onClick={() => setChoosing(!choosing)}>New monitor or follow-up</button>} />
    {choosing && <section className="panel stack"><h2>What do you want to watch?</h2><button onClick={() => choose("finding")}>Finding match — explicit subjects and keywords in published findings</button>{structured && <button onClick={() => choose("condition")}>Structured condition — evaluate supported inputs and thresholds</button>}<button onClick={() => choose("follow-up")}>Follow-up — retain an open question or milestone</button><p className="small muted">Creation saves the selected definition. It does not start collection, enable a schedule, publish or send notifications.</p></section>}
    <div className="section-tabs" role="group" aria-label="Monitoring views">{[["all", "All monitoring"], ["findings", "Finding matches & follow-ups"], ...(structured ? [["conditions", "Structured conditions"]] : [])].map(([value, label]) => <button key={value} aria-pressed={view === value} onClick={() => setParams(previous => { const next = new URLSearchParams(previous); next.set("view", value); next.delete("watch_id"); next.delete("monitor_id"); next.delete("create"); next.delete("new_condition"); return next; })}>{label}</button>)}</div>
    {view === "all" ? <MonitoringSummary /> : view === "conditions" ? <StructuredMonitoring /> : <FindingMonitoring />}
  </div>;
}

function FindingMonitoring() {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "open";
  const watchId = params.get("watch_id");
  const scope = params.get("scope") ?? "all";
  const { data, error, reload, setData } = useApi<WatchPage | W[]>(`/intel/watch?status=${encodeURIComponent(status)}${watchId ? `&watch_id=${encodeURIComponent(watchId)}` : ""}&with_history=true`);
  const allRows = Array.isArray(data) ? data : data?.items;
  const rows = allRows?.filter((row) => watchId || scope === "all" || (scope === "personal" ? Boolean(row.owner) : !row.owner));
  const unavailable = !data || Array.isArray(data) ? 0 : data.history_unavailable;
  const act = useAction();
  const { me, readOnly, asOf, configuration, isOperator, toast } = useApp();
  const [assigning, setAssigning] = useState<string | null>(null);
  const [editing, setEditing] = useState<W | null>(null);
  const [editText, setEditText] = useState("");
  const [editRule, setEditRule] = useState("{}");
  const [archiving, setArchiving] = useState<W | null>(null);
  const pending = useRef(new Set<string>());
  const [saving, setSaving] = useState(new Set<string>());
  const set = async (id: string, body: Record<string, unknown>, msg: string) => {
    if (pending.current.has(id) || readOnly || asOf) return false;
    pending.current.add(id); setSaving(new Set(pending.current));
    try {
      const updated = await act(() => api.patch<W>(`/intel/watch/${encodeURIComponent(id)}`, body), msg);
      if (updated === undefined) return false;
      setData((page) => {
        if (!page) return null;
        const update = (items: W[]) => items.map((row) => row.id === id ? updated : row);
        return Array.isArray(page) ? update(page) : { ...page, items: update(page.items) };
      });
      reload();
      return true;
    } finally { pending.current.delete(id); setSaving(new Set(pending.current)); }
  };
  return (
    <div>
      <p className="small muted">Personal monitors are private; shared follow-ups retain workspace visibility. Review matching evidence before drawing a conclusion.</p>
      {watchId && <p className="small muted">Showing a linked watch. <button onClick={() => setParams((previous) => { const next = new URLSearchParams(previous); next.delete("watch_id"); return next; })}>Show all watches</button></p>}
      {assigning && <LegacyFollowUpAssignment key={assigning} identifier={assigning} onClose={() => setAssigning(null)} />}
      <div className="filters" role="group" aria-label="Status filter">
        <span className="label">status</span>
        {[["open", "Active"], ["confirmed,refuted", "Matches"], ["confirmed", "Matches found"], ["refuted", "Contradicting matches"], ["expired", "Expired"], ["closed", "Archived"], ["all", "All"]].map(([k, l]) => (
          <button key={k} aria-pressed={status === k} className={status === k ? "primary" : ""} onClick={() => setParams((p) => { const n = new URLSearchParams(p); n.set("status", k); return n; })}>{l}</button>
        ))}
      </div>
      <div className="filters" role="group" aria-label="Monitoring ownership">{[["all", "All monitoring"], ["personal", "Personal monitors"], ["shared", "Shared follow-ups"]].map(([key, label]) => <button key={key} aria-pressed={scope === key} onClick={() => setParams((previous) => { const next = new URLSearchParams(previous); next.set("scope", key); next.delete("watch_id"); return next; })}>{label}</button>)}</div>
      {!isOperator && <p className="permission-notice">You can edit your personal monitors. Shared follow-ups require Operator or Admin access.</p>}
      {editing && <form className="panel configuration-fields" onSubmit={async (event) => { event.preventDefault(); try { const rule = JSON.parse(editRule); if (await set(editing.id, { text: editText, rule, expected_revision: editing.revision }, "Monitor updated")) setEditing(null); } catch (exception) { toast(friendly(exception), "error"); } }}><h3>Edit monitor or follow-up</h3><label>Description<input required value={editText} onChange={(event) => setEditText(event.target.value)} /></label><label>Matching criteria<textarea className="mono" rows={5} value={editRule} onChange={(event) => setEditRule(event.target.value)} /></label><div className="row"><button className="primary" disabled={readOnly || Boolean(asOf) || saving.has(editing.id)}>Save changes</button><button type="button" onClick={() => setEditing(null)}>Cancel</button></div></form>}
      {archiving && <div className="panel stack" role="alertdialog" aria-label="Archive monitor"><p>Archive “{archiving.text}”? Monitoring stops and its history is retained.</p><div className="row"><button disabled={saving.has(archiving.id)} onClick={async () => { if (await set(archiving.id, { status: "closed", expected_revision: archiving.revision }, "Monitor archived")) setArchiving(null); }}>Archive</button><button onClick={() => setArchiving(null)}>Cancel</button></div></div>}
      <WatchHistoryNotice count={unavailable} />
      {!data ? <><Loading error={error} />{error && <button onClick={reload}>Retry loading watches</button>}</> : arr(rows).length === 0 ? <Empty>{watchId ? "Linked watch not found or unavailable in this view." : unavailable ? "No recorded watch conditions with this status." : "No watch conditions with this status."}</Empty> : (
        <section className="panel table-wrap watch-table">
          <table>
            <thead><tr><th>Kind</th><th>Condition</th><th>Status</th><th>Due</th><th>Resolved by</th><th>Change</th></tr></thead>
            <tbody>{arr<W>(rows).map((w) => {
              const ins = typeof w.insight === "string" ? { id: w.insight } : obj(w.insight) as { id?: string; claim?: string };
              return (
                <tr key={w.id}>
                  <td><span className="badge">{w.kind === "rule" || w.kind === "watch" || w.kind === "insight" ? "Monitor" : w.kind === "crux" ? "Open question" : w.kind === "falsifier" ? "Contradicting evidence" : w.kind === "catalyst" ? "Milestone" : readableName(w.kind ?? "Follow-up")}</span><div className="small muted">{w.owner ? "Private" : "Shared"}</div>{isSample(w) && <span className="badge warn">Sample data</span>}</td>
                  <td><CitedText text={w.text} />
                    {ins.id && <div className="small"><Link to={`/intel/insight/${encodeURIComponent(ins.id)}`}>{ins.claim ?? "Source finding"}</Link></div>}
                    {w.rule != null && <details className="small muted"><summary>Matching criteria</summary><div className="mono">{Object.entries(obj(w.rule)).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : str(v)}`).join(" · ")}</div></details>}
                  </td>
                  <td>{w.status === "confirmed" ? <span className="badge ok">Match found</span> : <StatusTag status={w.status} />}</td>
                  <td className="small">
                    <WatchDueDate value={w.due_at ? String(w.due_at).slice(0, 10) : ""} disabled={readOnly || Boolean(asOf) || saving.has(w.id) || (!w.owner && !isOperator)}
                      save={(v) => set(w.id, { due_at: v || null }, `Due ${v ? day(v) : "cleared"}`)} />
                  </td>
                  <td className="small">{w.matched ? <><Link to={`/intel/insight/${encodeURIComponent(str(w.matched.id))}`}>{w.matched.claim ?? w.matched.id}</Link>
                    {w.matched.evidence != null && (!Array.isArray(w.matched.evidence) || w.matched.evidence.length > 0) && <div className="muted"><CitedText text={arr(w.matched.evidence).length ? arr(w.matched.evidence).map((e) => `[${str(e)}]`).join(" ") : str(w.matched.evidence)} /></div>}</> : <span className="muted">–</span>}</td>
                  <td>
                    <SelectField value={w.status ?? "open"} disabled={readOnly || Boolean(asOf) || saving.has(w.id) || (!w.owner && !isOperator)} aria-label="Change status" onValueChange={selectedValue => set(w.id, { status: selectedValue }, `Marked ${selectedValue}`)}>
                      {STATUSES.map((s) => <SelectOption key={s} value={s}>{s === "closed" ? "Archived" : s === "confirmed" ? "Match found" : s === "refuted" ? "Contradicting match" : readableName(s)}</SelectOption>)}
                    </SelectField>
                    {configuration?.navigation.some(view => view.capability === "portfolio") && <button disabled={readOnly || !!asOf || !["analyst", "operator", "admin"].includes(me?.role ?? "")} onClick={() => setAssigning(w.id)}>Assign research review</button>}
                    <div className="row"><button disabled={readOnly || Boolean(asOf) || saving.has(w.id) || (!w.owner && !isOperator) || w.status === "closed"} title={!w.owner && !isOperator ? "Shared follow-ups require Operator or Admin access" : undefined} onClick={() => { setEditing(w); setEditText(w.text ?? ""); setEditRule(JSON.stringify(w.rule ?? {}, null, 2)); }}>Edit</button>{w.status === "closed" ? <button disabled={readOnly || Boolean(asOf) || (!w.owner && !isOperator)} onClick={() => set(w.id, { status: "open", expected_revision: w.revision }, "Monitor restored")}>Restore</button> : <button disabled={readOnly || Boolean(asOf) || saving.has(w.id) || (!w.owner && !isOperator)} onClick={() => setArchiving(w)}>Archive</button>}</div>
                  </td>
                </tr>
              );
            })}</tbody>
          </table>
        </section>
      )}
      {asOf ? <div className="small muted">Monitoring is read-only during replay. Return to live to make changes.</div> : params.has("create") && <NewRule key={params.get("create") ?? "finding"} onDone={reload} />}
    </div>
  );
}
