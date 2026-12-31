import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { MoreHorizontal, X } from "lucide-react";
import { Link } from "react-router";
import { api, friendly } from "../../api";
import { useApi, useModalFocus } from "../../hooks";
import { useApp } from "../../context";
import { Button } from "../ui/button";
interface Conversation { id: string; title: string; archived_at?: string | null }
export function ConversationManager({ onOpen }: { onOpen?: () => void }) {
  const { readOnly, asOf, toast } = useApp();
  const [open, setOpen] = useState(false);
  const [archived, setArchived] = useState(false);
  const [editing, setEditing] = useState<Conversation | null>(null);
  const [title, setTitle] = useState("");
  const [confirm, setConfirm] = useState<Conversation | null>(null);
  const [busy, setBusy] = useState(false);
  const chats = useApi<Conversation[]>(open ? "/conversations?include_archived=true" : null);
  const dialog = useRef<HTMLDivElement>(null);
  useModalFocus(dialog, open, () => setOpen(false));
  async function save(action: () => Promise<unknown>) {
    if (busy || readOnly || asOf) return; setBusy(true);
    try { await action(); chats.reload(); setEditing(null); setConfirm(null); window.dispatchEvent(new Event("fi:conversations")); toast("Conversation updated", "ok"); }
    catch (error) { toast(friendly(error), "error"); } finally { setBusy(false); }
  }
  return <>
    <Button variant="ghost" size="icon" aria-label="Manage my chats" title="Manage my chats" aria-haspopup="dialog" aria-expanded={open} onClick={() => { onOpen?.(); setOpen(true); }}><MoreHorizontal size={16} /></Button>
    {open && createPortal(<><div className="drawer-overlay" onClick={() => setOpen(false)} /><div ref={dialog} role="dialog" aria-modal="true" aria-label="My chats" className="drawer stack" data-modal-open>
      <div className="row between"><h2>My chats</h2><Button variant="ghost" size="icon" aria-label="Close chat management" onClick={() => setOpen(false)}><X size={18} /></Button></div>
      <p className="small muted">Only your conversations appear here. Archive retains messages; stop an active response before archiving.</p>{(readOnly || asOf) && <p className="permission-notice">This account or historical view is read-only.</p>}<div className="row"><button aria-pressed={!archived} onClick={() => setArchived(false)}>Current</button><button aria-pressed={archived} onClick={() => setArchived(true)}>Archived</button></div>
      {chats.error && <p role="alert">{chats.error}</p>}
      {chats.loading && <p className="small muted" role="status">Loading chats…</p>}
      {!chats.loading && !chats.error && !(chats.data ?? []).some(chat => Boolean(chat.archived_at) === archived) && <p className="small muted">{archived ? "No archived chats." : "No chats yet."}</p>}
      {editing && <form className="row" onSubmit={(event) => { event.preventDefault(); save(() => api.patch(`/conversations/${encodeURIComponent(editing.id)}`, { title })); }}><input required maxLength={160} aria-label="Conversation title" value={title} onChange={(event) => setTitle(event.target.value)} /><Button disabled={busy}>Save title</Button><Button type="button" variant="ghost" onClick={() => setEditing(null)}>Cancel</Button></form>}
      {confirm && <div className="panel" role="alertdialog" aria-label="Archive conversation"><p>Archive “{confirm.title}”? You can restore it from Archived.</p><div className="row"><Button disabled={busy} onClick={() => save(() => api.delete(`/conversations/${encodeURIComponent(confirm.id)}`))}>Archive chat</Button><Button variant="ghost" onClick={() => setConfirm(null)}>Cancel</Button></div></div>}
      <div className="stack">{(chats.data ?? []).filter((chat) => Boolean(chat.archived_at) === archived).map((chat) => <div className="row between" key={chat.id}>{chat.archived_at ? <span>{chat.title}</span> : <Link onClick={() => setOpen(false)} to={`/intel/ask/${encodeURIComponent(chat.id)}`}>{chat.title}</Link>}<div className="row">{!chat.archived_at && <Button variant="outline" disabled={busy || readOnly || Boolean(asOf)} onClick={() => { setEditing(chat); setTitle(chat.title); }}>Rename</Button>}<Button variant="outline" disabled={busy || readOnly || Boolean(asOf)} onClick={() => chat.archived_at ? save(() => api.post(`/conversations/${encodeURIComponent(chat.id)}/restore`)) : setConfirm(chat)}>{chat.archived_at ? "Restore" : "Archive"}</Button></div></div>)}</div>
    </div></>, document.body)}
  </>;
}
