import { LineListInput } from "../ui/LineListInput";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
import { Loading } from "../ui";
import { Button } from "../ui/button";
interface Following { entities: string[]; tickers: string[]; muted_types: string[]; revision: string }
export function FollowingPreferences() {
  const state = useApi<Following>("/intel/preferences/following");
  const { readOnly, asOf, toast } = useApp();
  const [draft, setDraft] = useState<Following | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setDraft(state.data), [state.data]);
  const locked = readOnly || Boolean(asOf) || busy;
  return <section className="panel stack gap-3"><h2>Followed and muted research</h2><p className="small muted">Followed records help prioritize your Overview. Muted types and records are hidden from your personal feed. These settings only affect you in this workspace.</p>
    {!draft ? <Loading error={state.error} /> : <form className="configuration-fields" onSubmit={async (event) => { event.preventDefault(); if (locked) return; setBusy(true); try { const saved = await api.put<Following>("/intel/preferences/following", { entities: draft.entities, tickers: draft.tickers, muted_types: draft.muted_types, expected_revision: draft.revision }); setDraft(saved); state.reload(); window.dispatchEvent(new Event("fi:resources")); toast("Followed and muted research saved", "ok"); } catch (exception) { toast(friendly(exception), "error"); } finally { setBusy(false); } }}>
      <fieldset disabled={locked} className="configuration-fields"><label>Followed record identifiers, one per line<LineListInput rows={3} value={draft.entities} onChange={(entities) => setDraft({ ...draft, entities })} /></label><Link to="/intel/entities">Find record identifiers in Directory →</Link>
        <label>Followed tickers, one per line<LineListInput rows={3} value={draft.tickers} onChange={(tickers) => setDraft({ ...draft, tickers })} /></label>
        <h3>Muted items</h3>{draft.muted_types.length ? draft.muted_types.map((value) => <div key={value} className="row between"><span>{value.startsWith("type:") ? `Finding type: ${value.slice(5)}` : `Record: ${value.startsWith("entity:") ? value.slice(7) : value.slice(value.indexOf(":") + 1)}`}</span><Button type="button" variant="outline" onClick={() => setDraft({ ...draft, muted_types: draft.muted_types.filter((item) => item !== value) })}>Unmute</Button></div>) : <p className="small muted">No muted items.</p>}
        <div className="row"><Button type="submit">{busy ? "Saving…" : "Save followed and muted research"}</Button><Button type="button" variant="ghost" onClick={() => setDraft(state.data)}>Discard changes</Button></div>
      </fieldset>
    </form>}{(readOnly || asOf) && <p className="permission-notice">This account or historical view is read-only. Return to a live, writable account to change personal preferences.</p>}
  </section>;
}
