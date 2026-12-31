import { SelectField, SelectOption } from "../components/SelectField";
import { useSearchParams } from "react-router";
import { useEffect, useRef, useState } from "react";
import { api, friendly } from "../api";
import { Button } from "../components/ui/button";
import { useApp } from "../context";

interface Entry { id: string; pack: string; kind: string; key: string; version: number; status: string; body_hash: string; body?: Record<string, unknown>; checks?: Record<string, any>; diff?: string }
interface Catalog { revision: number; kinds: string[]; objects: Entry[] }

export default function WorkspaceCatalog({ workspaceId }: { workspaceId: string }) {
  const [params] = useSearchParams();
  const requested = params.get("configuration");
  const { workspaceChange } = useApp();
  const base = `/workspaces/${workspaceId}/catalog`;
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [selected, setSelected] = useState<Entry | null>(null);
  const [kind, setKind] = useState("rules"), [pack, setPack] = useState("research"), [key, setKey] = useState("");
  const [body, setBody] = useState("{}"), [note, setNote] = useState("");
  const [schema, setSchema] = useState<unknown>(null);
  const [reviewed, setReviewed] = useState(false), [working, setBusy] = useState(false);
  const busy = working || Boolean(workspaceChange);
  const [error, setError] = useState(""), [notice, setNotice] = useState("");
  const pending = useRef(false);
  async function perform(fn: () => Promise<unknown>) {
    if (pending.current) return;
    pending.current = true; setBusy(true); setError(""); setNotice("");
    try { await fn(); } catch (e) { setError(friendly(e)); } finally { pending.current = false; setBusy(false); }
  }
  async function load() { const next = await api.get<Catalog>(base); setCatalog(next); return next; }
  async function choose(row: Entry) {
    const detail = await api.get<Entry>(`${base}/objects/${encodeURIComponent(row.id)}`);
    setSelected(detail); setPack(row.pack); setKind(row.kind); setKey(row.key);
    setBody(JSON.stringify(detail.body, null, 2)); setNote(""); setReviewed(false); setSchema(null);
  }
  const active = catalog?.objects.find((row) => row.pack === pack && row.kind === kind && row.key === key && row.status === "active");
  let unchanged = false;
  try { unchanged = Boolean(selected?.body && JSON.stringify(selected.body) === JSON.stringify(JSON.parse(body))); } catch { /* incomplete JSON */ }
  const draft = selected && ["draft", "shadow"].includes(selected.status) && unchanged;
  const passed = draft && selected.checks?.tested_body_hash === selected.body_hash && selected.checks?.workspace_revision === catalog?.revision && selected.checks?.dry_run?.ok;
  useEffect(() => { if (requested) perform(async () => { const next = await load(); const row = next.objects.find((item) => item.id === requested); if (row) await choose(row); else setError("This configuration draft is no longer available."); }); }, [requested, workspaceId]);
  return <section id="research-configuration" className="panel stack gap-4"><h2>Research configuration</h2>
    <p className="small muted">Sources, agents, prompts, rules and workflows are shared by this workspace. Save a draft, run checks, then review and publish it for everyone. Earlier versions can be copied into a new draft.</p>
    {error && <p className="error-box" role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    <Button variant="outline" disabled={busy} onClick={() => perform(load)}>Load shared research configuration</Button>
    {catalog && <><fieldset disabled={busy} className="stack gap-3">
      <label>Configuration kind<SelectField aria-label="Configuration kind" value={kind} onValueChange={selectedValue => { setKind(selectedValue); setSelected(null); setSchema(null); setReviewed(false); }}>{catalog.kinds.map((value) => <SelectOption key={value} value={value}>{value.replaceAll("_", " ")}</SelectOption>)}</SelectField></label>
      <div className="stack gap-2 max-h-80 overflow-auto">{catalog.objects.filter((row) => row.kind === kind).map((row) => <div className="row between" key={row.id}><span>{row.pack} / {row.key} · version {row.version} · {row.status}</span><Button variant="ghost" onClick={() => perform(() => choose(row))}>Open {row.key} version {row.version}</Button></div>)}</div>
      <Button variant="outline" onClick={() => { setSelected(null); setKey(""); setBody("{}"); setNote(""); setReviewed(false); }}>New configuration</Button>
      <label>Catalog identifier<input value={pack} disabled={Boolean(selected)} onChange={(e) => setPack(e.target.value)} /></label>
      <label>Configuration identifier<input value={key} disabled={Boolean(selected)} onChange={(e) => setKey(e.target.value)} /></label>
      <Button variant="ghost" onClick={() => perform(async () => setSchema(await api.get(`${base}/schemas/${kind}`)))}>Show required fields</Button>
      {schema !== null && <details open><summary>Configuration format</summary><pre className="mono overflow-auto max-h-72">{JSON.stringify(schema, null, 2)}</pre></details>}
      <label>Configuration content<textarea className="mono w-full" rows={16} value={body} onChange={(e) => { setBody(e.target.value); setReviewed(false); }} /></label>
      <p className="small muted">Store connector passwords and API keys in encrypted connection settings. They cannot be saved here.</p>
      <label>Research configuration change note<input value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} /></label>
      <Button disabled={!key.trim() || !pack.trim()} onClick={() => perform(async () => {
        const saved = await api.post<Entry>(`${base}/drafts`, { expected_revision: catalog.revision, expected_active_version: active?.version ?? null, pack, kind, key, body: JSON.parse(body), change_note: note });
        await load(); await choose(saved); setNotice(`Saved shared draft version ${saved.version}.`);
      })}>{selected ? "Save as new configuration draft" : "Save research configuration draft"}</Button>
      {draft && <Button variant="outline" onClick={() => perform(async () => {
        await api.post(`${base}/objects/${selected.id}/checks`, { expected_revision: catalog.revision, sample: 10 });
        await choose(selected); setNotice("Checks finished. Review the results before publishing.");
      })}>Run configuration checks</Button>}
    </fieldset>
    {selected && <div className="stack gap-3"><h3>Review {selected.key} version {selected.version}</h3><p className="small muted">Activation changes future research for everyone. Running work retains its pinned configuration.</p>
      <details open><summary>Changes from active version</summary><pre className="mono overflow-auto max-h-80">{selected.diff || "No content changes."}</pre></details>
      {selected.checks && <details><summary>Check results</summary><pre className="mono overflow-auto max-h-80">{JSON.stringify(selected.checks, null, 2)}</pre></details>}
      {draft && <><label className="row"><input type="checkbox" checked={reviewed} disabled={busy || !passed} onChange={(e) => setReviewed(e.target.checked)} />I reviewed these changes and their check results</label>
        <Button disabled={busy || !passed || !reviewed} onClick={() => perform(async () => {
          await api.post(`${base}/publish`, { expected_revision: catalog.revision, drafts: { [selected.id]: selected.body_hash } });
          await load(); await choose(selected); window.dispatchEvent(new Event("fundthesia:configuration-updated")); setNotice("Shared research configuration published for this workspace.");
        })}>Activate research configuration</Button></>}
    </div>}</>}
  </section>;
}
