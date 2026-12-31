import { SelectField, SelectOption } from "../../components/SelectField";
import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { NotificationLinks } from "../../components/intel/NotificationLinks";
import { dt } from "../../format";
import { api, friendly } from "../../api";
import { Markdown } from "../../components/intel/Markdown";
import { Empty, Loading, PageHead } from "../../components/ui";
import { Button } from "../../components/ui/button";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
interface Note { notification_id: string; title: string; body: string; created_at: string; read_at: string | null; source_kind?: string; source_ref?: string | null; data: { links?: unknown } | null }
interface Feed { items: Note[]; total: number; unread: number }
const PAGE_SIZE = 50;
export default function Inbox() {
  const [params, setParams] = useSearchParams();
  const requestedStatus = params.get("status") ?? "inbox";
  const status = ["inbox", "unread", "archived"].includes(requestedStatus) ? requestedStatus : "inbox";
  const requestedOffset = Number(params.get("offset") ?? "0");
  const offset = Number.isSafeInteger(requestedOffset) && requestedOffset >= 0 ? requestedOffset : 0;
  const path = `/notifications?status=${status}&offset=${offset}`;
  const currentPath = useRef(path);
  currentPath.current = path;
  const { data, error, reload, setData } = useApi<Feed>(path);
  const pending = useRef(new Set<string>());
  const [saving, setSaving] = useState(new Set<string>());
  const [refreshError, setRefreshError] = useState("");
  const refreshSequence = useRef(0);
  useEffect(() => { refreshSequence.current += 1; setRefreshError(""); }, [path]);
  const { readOnly, toast } = useApp();
  const page = useCallback((next: number, replace = false) => setParams((previous) => {
    const nextParams = new URLSearchParams(previous);
    if (next) nextParams.set("offset", String(next)); else nextParams.delete("offset");
    return nextParams;
  }, { replace }), [setParams]);
  useEffect(() => {
    if (!data) return;
    const last = Math.max(0, Math.floor((data.total - 1) / PAGE_SIZE) * PAGE_SIZE);
    if (offset > last) page(last, true);
  }, [data, offset, page]);
  async function update(id: string, body: unknown) {
    if (readOnly || pending.current.has(id)) return;
    pending.current.add(id); setSaving(new Set(pending.current));
    let saved = false;
    let sequence = 0;
    try {
      await api.patch(`/notifications/${encodeURIComponent(id)}`, body);
      saved = true; window.dispatchEvent(new Event("fi:notifications"));
      if (currentPath.current !== path) return;
      sequence = ++refreshSequence.current;
      const refreshed = await api.get<Feed>(path);
      if (currentPath.current === path && sequence === refreshSequence.current) { setData(refreshed); setRefreshError(""); }
    } catch (e) {
      if (saved) {
        if (currentPath.current === path && sequence === refreshSequence.current) setRefreshError(`Notification saved, but the inbox could not refresh. ${friendly(e)}`);
      } else toast(friendly(e), "error");
    } finally { pending.current.delete(id); setSaving(new Set(pending.current)); }
  }
  return <><PageHead title="Notifications" sub="Research responses, monitoring matches and shared workspace updates." right={<SelectField aria-label="Notification filter" value={status} onValueChange={selectedValue => {
    const nextStatus = selectedValue;
    setRefreshError("");
    setParams((previous) => { const next = new URLSearchParams(previous); next.delete("offset"); if (nextStatus === "inbox") next.delete("status"); else next.set("status", nextStatus); return next; });
  }}><SelectOption value="inbox">Inbox</SelectOption><SelectOption value="unread">Unread</SelectOption><SelectOption value="archived">Archived</SelectOption></SelectField>} />
    {refreshError && <p role="alert" className="error-box">{refreshError}</p>}
    {(error || refreshError) && <Button variant="outline" onClick={() => { setRefreshError(""); reload(); }}>Retry loading inbox</Button>}
    {!data ? <Loading error={error} /> : <>{data.items.map((n) => <article key={n.notification_id} className={`panel stack notification-card ${!n.read_at ? "unread" : ""}`}><div className="row between"><h2 className="font-semibold">{!n.read_at && <span className="notification-dot" aria-label="Unread" />}{n.title}</h2><time className="small muted" dateTime={n.created_at} title={new Date(n.created_at).toLocaleString()}>{dt(n.created_at)}</time></div><Markdown text={n.body} /><div className="row"><NotificationLinks links={n.data?.links} watchId={n.source_kind === "watch" ? n.source_ref : undefined} />{!readOnly && <><Button variant="ghost" disabled={saving.has(n.notification_id)} onClick={() => update(n.notification_id, { read: !n.read_at })}>{n.read_at ? "Mark unread" : "Mark read"}</Button><Button variant="ghost" disabled={saving.has(n.notification_id)} onClick={() => update(n.notification_id, { archived: status !== "archived" })}>{status === "archived" ? "Restore" : "Archive"}</Button></>}</div></article>)}{!data.items.length && <Empty>No notifications.</Empty>}<div className="row"><Button variant="outline" disabled={!offset} onClick={() => page(Math.max(0, offset - PAGE_SIZE))}>Previous</Button><span className="small muted">{data.total} notifications</span><Button variant="outline" disabled={offset + PAGE_SIZE >= data.total} onClick={() => page(offset + PAGE_SIZE)}>Next</Button></div></>}
  </>;
}
