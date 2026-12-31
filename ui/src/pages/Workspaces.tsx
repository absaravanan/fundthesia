import { appPath } from "../appPath";
import { useRef, useState } from "react";
import { api, friendly } from "../api";
import { useApp } from "../context";
import { workspaceHref, type WorkspaceSummary } from "../workspace";
import { Button } from "../components/ui/button";

export default function Workspaces() {
  const { workspaces, me } = useApp();
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const request = useRef({ body: "", key: "" });
  return <main className="main workspaces-page max-w-4xl mx-auto stack gap-6">
    <div><h1>Workspaces</h1><p className="muted">Each workspace has shared settings and insights. Your chats, drafts and working material stay private until you choose to share.</p></div>
    <div className="stack">{workspaces.map((w) => <section className="panel row between" key={w.id}>
      <div><strong>{w.name}</strong><p className="small muted">{w.role} · {w.status}{!w.runtime_ready ? " · setup in progress" : ""}</p></div>
      {w.status === "archived" && <a className="btn" href={workspaceHref(w.id, w.runtime_ready ? "/intel" : "/workspace/settings")}>View saved records</a>}
      {w.status === "active" ? <a className="btn" href={workspaceHref(w.id, w.runtime_ready ? "/intel" : "/workspace/settings")}>Open workspace</a> : w.role === "admin" && !me?.read_only && !w.read_only ? <Button variant="outline" disabled={busy} onClick={async () => { setBusy(true); setError(""); try { await api.post(`/workspaces/${w.id}/status`, { status: "active" }); window.location.assign(workspaceHref(w.id, "/workspace/settings")); } catch (err) { setError(friendly(err)); } finally { setBusy(false); } }}>Restore workspace</Button> : <span className="small muted">Ask an administrator with write access to restore this workspace.</span>}
    </section>)}</div>
    {!workspaces.length && <p>You do not have a workspace yet. Create one or ask a workspace administrator to add your account.</p>}
    {!me?.read_only && <form className="panel stack gap-3" onSubmit={async (e) => {
      e.preventDefault(); setBusy(true); setError("");
      const body = JSON.stringify({ name: name.trim(), slug: slug.trim() });
      if (request.current.body !== body) request.current = { body, key: crypto.randomUUID() };
      try {
        const w = await api.post<WorkspaceSummary>("/workspaces", { ...JSON.parse(body), request_id: request.current.key });
        window.location.assign(workspaceHref(w.id, "/workspace/settings"));
      } catch (err) { setError(friendly(err)); } finally { setBusy(false); }
    }}><h2>Create workspace</h2><p className="small muted">Starts with generic settings and your administrator membership. Members use the same shared configuration.</p>
      <label>Name<input value={name} onChange={(e) => setName(e.target.value)} required maxLength={100} disabled={busy} /></label>
      <label>Address<input value={slug} onChange={(e) => setSlug(e.target.value)} required pattern="[a-z][a-z0-9]*(-[a-z0-9]+)*" maxLength={64} disabled={busy} placeholder="my-fund" /></label>
      <Button type="submit" disabled={busy}>{busy ? "Creating…" : "Create workspace"}</Button>
    </form>}
    {error && <p role="alert" className="error-box">{error}</p>}
    <a href={appPath("/login")}>Account & sign in</a>
  </main>;
}
