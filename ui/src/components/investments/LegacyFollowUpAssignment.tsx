import { useRef, useState } from "react";
import { Link } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
import { SelectField, SelectOption } from "../SelectField";
import { Loading } from "../ui";
import type { MonitoringReferences, ReviewItem } from "./monitorTypes";

interface SourceSelection { source: { id: string; text: string; status: string; owner: string | null }; source_revision: string; qualification: string }
export function LegacyFollowUpAssignment({ identifier, onClose }: { identifier: string; onClose: () => void }) {
  const { me, isOperator, readOnly, asOf } = useApp();
  const source = useApi<SourceSelection>(`/intel/investments/legacy-follow-ups/${encodeURIComponent(identifier)}`);
  const [cursor, setCursor] = useState("");
  const assignments = useApi<{ items: { id: string; title: string; fund_id: string; visibility: string }[]; next_cursor: string | null }>(`/intel/investments/legacy-follow-ups/${encodeURIComponent(identifier)}/assignments?limit=5${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`);
  const refs = useApi<MonitoringReferences>("/intel/investments/references");
  const [fund, setFund] = useState(""), [assignee, setAssignee] = useState(me?.user_id ?? ""), [due, setDue] = useState(""), [priority, setPriority] = useState("medium"), [visibility, setVisibility] = useState("private"), [rationale, setRationale] = useState("");
  const [busy, setBusy] = useState(false), [error, setError] = useState(""), [saved, setSaved] = useState<ReviewItem | null>(null);
  const lock = useRef(false), key = useRef(crypto.randomUUID()), signature = JSON.stringify([fund, assignee, due, priority, visibility, rationale, source.data?.source_revision]);
  const previous = useRef(signature);
  if (previous.current !== signature) { previous.current = signature; key.current = crypto.randomUUID(); }
  return <section className="panel stack" aria-label="Assign legacy follow-up"><h3>Assign finding-match review</h3>
    {!source.data ? <Loading error={source.error} /> : saved ? <><p>Research review assigned. The original watch and its matching history are unchanged.</p><Link to={`/intel/book?fund=${encodeURIComponent(saved.fund_id)}&view=reviews&review_item_id=${encodeURIComponent(saved.id)}`}>Open assigned research review →</Link></> : <form className="stack" onSubmit={async event => { event.preventDefault(); if (lock.current || readOnly || asOf) return; lock.current = true; setBusy(true); setError(""); try {
      setSaved(await api.post<ReviewItem>(`/intel/investments/legacy-follow-ups/${encodeURIComponent(identifier)}/assign`, { fund_id: fund, assignee_id: visibility === "private" ? me?.user_id : assignee, due_at: new Date(due).toISOString(), priority, visibility, rationale, expected_source_revision: source.data!.source_revision, idempotency_key: key.current })); assignments.reload();
    } catch (e) { setError(friendly(e)); } finally { lock.current = false; setBusy(false); } }}><fieldset className="stack border-0 p-0 m-0 min-w-0" disabled={busy || readOnly || !!asOf}>
      <p>{source.data.source.text}</p><p className="small muted">Captured watch status: {source.data.source.status}. {source.data.qualification}</p>
      <label>Fund<SelectField value={fund} onValueChange={setFund}><SelectOption value="">Choose fund</SelectOption>{refs.data?.funds.map(row => <SelectOption key={row.id} value={row.id}>{row.name}</SelectOption>)}</SelectField></label>
      <label>Review visibility<SelectField value={visibility} onValueChange={setVisibility}><SelectOption value="private">Private · assigned to me</SelectOption>{isOperator && !source.data.source.owner && <SelectOption value="workspace">Workspace</SelectOption>}</SelectField></label>
      {visibility === "workspace" && <label>Review owner<SelectField value={assignee} onValueChange={setAssignee}>{refs.data?.assignees.map(row => <SelectOption key={row.id} value={row.id}>{row.name}</SelectOption>)}</SelectField></label>}
      <label>Review deadline<input required type="datetime-local" value={due} onChange={e => setDue(e.target.value)} /></label>
      <label>Priority<SelectField value={priority} onValueChange={setPriority}>{["critical", "high", "medium", "low"].map(value => <SelectOption key={value} value={value}>{value}</SelectOption>)}</SelectField></label>
      <label>Why this needs investment review<textarea required minLength={20} maxLength={5000} value={rationale} onChange={e => setRationale(e.target.value)} /></label>
      {refs.error && <Loading error={refs.error} />}<button disabled={!fund || !due || rationale.trim().length < 20}>Assign research review</button>
    </fieldset></form>}
    {assignments.data && assignments.data.items.length > 0 && <div className="stack"><strong>Existing assignments you can access</strong>{assignments.data.items.map(row => <Link key={row.id} to={`/intel/book?fund=${encodeURIComponent(row.fund_id)}&view=reviews&review_item_id=${encodeURIComponent(row.id)}`}>{row.title} · {row.visibility}</Link>)}<div className="row">{cursor && <button type="button" onClick={() => setCursor("")}>Newest assignments</button>}{assignments.data.next_cursor && <button type="button" onClick={() => setCursor(assignments.data!.next_cursor!)}>Older assignments</button>}</div></div>}
    {assignments.error && <Loading error={assignments.error} />}{error && <p role="alert">{error}</p>}<button type="button" disabled={busy} onClick={onClose}>{saved ? "Done" : "Cancel"}</button>
  </section>;
}
