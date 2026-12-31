import { Link } from "react-router";
import { apiUrl } from "../../workspace";
import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router";
import { api, friendly, token } from "../../api";
import { Markdown } from "../../components/intel/Markdown";
import { Empty, Loading, PageHead } from "../../components/ui";
import { Button } from "../../components/ui/button";
import { useApp } from "../../context";
import { useApi } from "../../hooks";

interface Item { id: string; title: string; filename?: string; size?: number; text?: string; updated_at: string }
const TYPES: Record<string, [string, string]> = { documents: ["document", "Documents"], wiki: ["wiki", "Notes"], files: ["file", "Files"], "quick-prompts": ["quick_prompt", "Suggested questions"] };
export default function Library() {
  const { section = "documents" } = useParams();
  const { tokenValue } = useApp();
  return <LibraryEditor key={`${section}:${tokenValue}`} section={section} />;
}

function LibraryEditor({ section }: { section: string }) {
  const [kind, title] = TYPES[section] ?? TYPES.documents;
  const { me, toast, readOnly, asOf } = useApp();
  const editable = !readOnly && !asOf && me?.permissions?.includes("console:manage_knowledge");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const { data, error, reload } = useApi<Item[]>(`/admin/knowledge?kind=${kind}`);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Item | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [text, setText] = useState("");
  const [editing, setEditing] = useState(false);
  const panel = useRef<HTMLElement>(null);
  useEffect(() => { if (selected || editing) panel.current?.scrollIntoView?.({ block: "start" }); }, [selected, editing]);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<{ id: string; item_id: string; title: string; text: string; score: number; embedding_model: string }[] | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const openVersion = useRef(0);
  const searchVersion = useRef(0);
  const [opening, setOpening] = useState(false);
  useEffect(() => () => { openVersion.current++; searchVersion.current++; }, []);
  function close() { openVersion.current++; setOpening(false); setSelected(null); setEditing(false); setConfirmDelete(false); }
  function clearResults() { searchVersion.current++; setResults(null); }
  async function open(id: string) {
    const version = ++openVersion.current;
    setOpening(true); setSelected(null); setEditing(false); setConfirmDelete(false);
    try {
      const item = await api.get<Item>(`/admin/knowledge/${id}`);
      if (version !== openVersion.current) return;
      setSelected(item); setEditTitle(item.title); setText(item.text ?? "");
    } catch (e) { if (version === openVersion.current) toast(friendly(e), "error"); }
    finally { if (version === openVersion.current) setOpening(false); }
  }
  async function search() {
    const version = ++searchVersion.current;
    if (kind !== "document" || query.trim().length < 2) { setResults(null); return; }
    try {
      const matches = await api.get<NonNullable<typeof results>>(`/admin/knowledge/search?q=${encodeURIComponent(query)}`);
      if (version === searchVersion.current) setResults(matches);
    } catch (e) { if (version === searchVersion.current) toast(friendly(e), "error"); }
  }
  const shown = data?.filter((i) => i.title.toLowerCase().includes(query.toLowerCase()));
  async function save() { setBusy(true); try { const body = { kind, title: editTitle, text }; if (selected && kind === "file") await api.patch(`/admin/knowledge/${selected.id}`, { title: editTitle, expected_updated_at: selected.updated_at }); else if (selected) await api.put(`/admin/knowledge/${selected.id}`, body); else await api.post("/admin/knowledge", body); close(); clearResults(); reload(); } catch (e) { toast(friendly(e), "error"); } finally { setBusy(false); } }
  async function upload(file: File) {
    setBusy(true);
    try {
      const csrf = document.cookie.split("; ").find((s) => s.startsWith("fi_csrf="))?.split("=")[1];
      const response = await fetch(apiUrl(`/admin/knowledge/upload?kind=${kind}&filename=${encodeURIComponent(file.name)}`), { method: "POST", headers: { ...(token() ? { Authorization: `Bearer ${token()}` } : {}), ...(csrf ? { "X-CSRF-Token": decodeURIComponent(csrf) } : {}) }, body: file });
      if (!response.ok) throw new Error((await response.json()).detail ?? "Upload failed"); clearResults(); reload(); toast("File uploaded", "ok");
    } catch (e) { toast(friendly(e), "error"); } finally { setBusy(false); }
  }
  async function download(id: string) {
    try { const r = await fetch(apiUrl(`/admin/knowledge/${id}/download`), { headers: token() ? { Authorization: `Bearer ${token()}` } : {} }); if (!r.ok) throw new Error("Could not download file"); const url = URL.createObjectURL(await r.blob()); const a = document.createElement("a"); a.href = url; a.download = selected?.filename ?? "download"; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); } catch (e) { toast(friendly(e), "error"); }
  }
  return <><PageHead title={title} sub={kind === "file" ? "Shared files stored in your configured blob store." : "Manage the knowledge available to your workspace."} right={editable && <div className="row">
    {(kind === "document" || kind === "file") && <label className="btn">Upload<input type="file" className="sr-only" aria-label="Upload file" disabled={busy} accept={kind === "document" ? ".pdf,.txt,.md,.csv" : undefined} onChange={(e) => { const file = e.target.files?.[0]; if (file) upload(file); e.target.value = ""; }} /></label>}
    {kind !== "file" && <Button disabled={busy} onClick={() => { close(); setEditTitle(""); setText(""); setEditing(true); }}>Create {kind.replace("_", " ")}</Button>}
  </div>} />
    <p className="small muted">Connections collect source material; the library manages available knowledge. {me?.permissions?.includes("console:view_connectors") && <Link to="/admin/connectors">Sources & integrations →</Link>}</p>
    {!editable && <p className="permission-notice">You can read this library. Creating, editing and deleting shared material requires Operator or Admin access.</p>}
    <form className="filters" onSubmit={(e) => { e.preventDefault(); void search(); }}><input aria-label="Search library" placeholder="Search…" value={query} onChange={(e) => { setQuery(e.target.value); clearResults(); }} />{kind === "document" && <Button type="submit" variant="outline">Search content</Button>}</form>
    {!data ? <Loading error={error} /> : <div className="panel table-wrap"><table><thead><tr><th>Title</th><th>Updated</th><th>Size</th><th /></tr></thead><tbody>{shown?.map((i) => <tr key={i.id}><td>{kind === "document" && editable && <input type="checkbox" aria-label={`Select ${i.title}`} checked={chosen.includes(i.id)} onChange={(e) => setChosen((v) => e.target.checked ? [...v, i.id] : v.filter((id) => id !== i.id))} />} {i.title}</td><td>{new Date(i.updated_at).toLocaleDateString()}</td><td>{i.size ? `${Math.ceil(i.size / 1024)} KB` : "—"}</td><td><Button variant="ghost" disabled={busy} onClick={() => open(i.id)}>Open</Button></td></tr>)}</tbody></table>{!shown?.length && <Empty>{query ? "No matching titles." : `No ${title.toLowerCase()} yet.`}</Empty>}</div>}
    {chosen.length > 0 && <Button variant="outline" onClick={async () => { try { await api.post("/admin/knowledge/compile-wiki", { title: `Research notes (${chosen.length} documents)`, document_ids: chosen }); toast("Notes created from selected documents", "ok"); setChosen([]); } catch (e) { toast(friendly(e), "error"); } }}>Create notes from {chosen.length} documents</Button>}
    {results && <section className="panel stack"><h2>Search results</h2>{results.map((r) => <div className="source-update" key={r.id}><Button variant="link" onClick={() => open(r.item_id)}>{r.title}</Button><p className="small whitespace-pre-wrap">{r.text}</p><span className="small muted">Similarity {r.score.toFixed(3)} · {r.embedding_model === "hash-384" ? "Keyword-based retrieval" : "Semantic retrieval"}</span></div>)}{!results.length && <Empty>No matching passages.</Empty>}</section>}
    {opening && <div className="panel row between" role="status">Loading item…<Button variant="ghost" onClick={close}>Cancel</Button></div>}
    {(selected || editing) && <section ref={panel} className="panel stack"><div className="row between"><h2>{editing ? (selected ? "Edit item" : "New item") : selected?.title}</h2><Button variant="ghost" disabled={busy} onClick={close}>Close</Button></div>
      {editing ? <><input aria-label="Title" value={editTitle} onChange={(e) => setEditTitle(e.target.value)} placeholder="Title" />{kind !== "file" && <textarea aria-label="Content" className="min-h-80" value={text} onChange={(e) => setText(e.target.value)} />}<Button className="self-start" disabled={busy || !editTitle.trim()} onClick={save}>Save</Button></> : <><Markdown text={selected?.text ?? ""} /><div className="row">{selected?.filename && <Button variant="outline" onClick={() => download(selected.id)}>Download</Button>}{editable && <Button variant="outline" onClick={() => setEditing(true)}>{kind === "file" ? "Rename" : "Edit"}</Button>}{editable && <Button variant="destructive" disabled={busy} onClick={() => setConfirmDelete(true)}>Delete</Button>}</div></>}
      {confirmDelete && selected && <div role="alertdialog" aria-label="Delete library item" className="panel stack"><p>Delete {selected.title}? This removes the item from the shared library and cannot be undone.</p><div className="row"><Button variant="destructive" disabled={busy} onClick={async () => { setBusy(true); try { await api.delete(`/admin/knowledge/${selected.id}`); close(); clearResults(); reload(); toast("Item deleted", "ok"); } catch (e) { toast(friendly(e), "error"); } finally { setBusy(false); } }}>Confirm delete</Button><Button disabled={busy} variant="ghost" onClick={() => setConfirmDelete(false)}>Cancel</Button></div></div>}
    </section>}
  </>;
}
