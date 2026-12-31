import { SelectField, SelectOption } from "../../components/SelectField";
import { InvestmentReviewAccess } from "../../components/admin/InvestmentReviewAccess";
import { useRef, useState } from "react";
import { Link } from "react-router";
import { api, friendly } from "../../api";
import { Button } from "../../components/ui/button";
import { Empty, Loading, PageHead } from "../../components/ui";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
import type { WorkspaceConfiguration } from "../../workspace";

interface Member { user_id: string; name: string; email: string; role: string; read_only: boolean; account_read_only: boolean; audiences: string[] | null }
const roles = ["viewer", "analyst", "operator", "admin"];
export default function Users() {
  const { configuration, me, tokenValue } = useApp();
  return <UsersPage key={`${configuration?.workspace.id}:${tokenValue}:${me?.role}:${me?.read_only}`} />;
}
function UsersPage() {
  const { configuration, me, toast, workspaceChange } = useApp();
  const allowed = Boolean(configuration?.permissions.manage_settings && me?.permissions?.includes("console:manage_users"));
  const base = `/workspaces/${configuration?.workspace.id}/members`;
  const { data, error, reload } = useApi<Member[]>(allowed ? base : null);
  const [query, setQuery] = useState("");
  const [editor, setEditor] = useState<Member | "new" | null>(null);
  const [removing, setRemoving] = useState<Member | null>(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  const inFlight = useRef(false);
  const disabled = busy || Boolean(workspaceChange);
  async function remove() {
    if (!removing || inFlight.current || disabled) return;
    inFlight.current = true; setBusy(true); setFailure("");
    try { await api.delete(`${base}/${encodeURIComponent(removing.user_id)}`); toast("Workspace access removed", "ok"); setRemoving(null); setEditor(null); reload(); }
    catch (e) { setFailure(friendly(e)); }
    finally { inFlight.current = false; setBusy(false); }
  }
  const filtered = (data ?? []).filter((m) => `${m.name} ${m.email} ${m.role}`.toLowerCase().includes(query.toLowerCase()));
  const admins = (data ?? []).filter((m) => m.role === "admin" && !m.read_only && !m.account_read_only).length;
  return <div className="stack gap-5">
    <PageHead title="Members & access" sub={`Manage membership and permissions${configuration ? ` for ${configuration.workspace.name}` : ""}.`} right={allowed ? <div className="row"><Button variant="outline" onClick={reload} disabled={disabled}>Refresh</Button><Button onClick={() => { setEditor("new"); setRemoving(null); setFailure(""); }} disabled={disabled}>Add member</Button></div> : undefined} />
    {!allowed ? <section className="panel stack"><h2>Administrator access required</h2><p>Your current workspace role is {me?.role ?? "unavailable"}{me?.read_only ? " (read-only)" : ""}. A writable workspace administrator can manage users and access.</p><Link to="/workspace/settings">Workspace settings</Link></section> : <>
      <p className="small muted">Access changes apply to this workspace. Members keep their own private chats, drafts and attachments. Removing membership retains their saved work.</p>
      {failure && <p role="alert" className="error-box">{failure}</p>}
      <div className="filters"><label className="grow">Search members<input type="search" placeholder="Name, email or role" value={query} onChange={(e) => setQuery(e.target.value)} /></label><span className="small muted">{filtered.length} members</span></div>
      {error ? <section className="panel stack"><p role="alert">{error}</p><Button variant="outline" onClick={reload}>Retry members</Button></section> : !data ? <Loading /> : !filtered.length ? <Empty>No members match your search.</Empty> : <div className="panel table-wrap"><table>
        <thead><tr><th>Member</th><th>Role</th><th>Access</th><th>Audiences</th><th>Actions</th></tr></thead>
        <tbody>{filtered.map((m) => {
          const self = m.user_id === me?.user_id;
          const lastAdmin = m.role === "admin" && !m.read_only && !m.account_read_only && admins === 1;
          return <tr key={m.user_id}><td><strong>{m.name || m.email}{self ? " (you)" : ""}</strong><div className="small muted">{m.email}</div></td><td>{m.role}</td><td>{m.account_read_only ? "Account read-only" : m.read_only ? "Workspace read-only" : "Role permissions"}</td><td>{m.audiences === null ? "All configured audiences" : m.audiences.map((id) => configuration?.settings.audiences.find((a) => a.id === id)?.name ?? id).join(", ") || "No audiences"}</td><td><div className="row"><Button variant="ghost" disabled={disabled || self} title={self ? "Ask another administrator to change your access" : "Edit member access"} onClick={() => { setEditor(m); setRemoving(null); setFailure(""); }}>Edit access</Button><Button variant="ghost" disabled={disabled || self || lastAdmin} title={lastAdmin ? "Keep at least one writable administrator" : self ? "Ask another administrator to remove your access" : "Remove workspace access"} onClick={() => { setRemoving(m); setEditor(null); setFailure(""); }}>Remove</Button></div></td></tr>;
        })}</tbody>
      </table></div>}
      {removing && <section className="panel stack gap-3" aria-label="Remove member"><h2>Remove {removing.name || removing.email}?</h2><p>They will lose access to this workspace on their next request, including through existing sessions and API tokens. Their account and saved work are retained.</p><div className="row"><Button autoFocus disabled={disabled} onClick={remove}>Confirm removal</Button><Button variant="ghost" disabled={busy} onClick={() => { setRemoving(null); setFailure(""); }}>Cancel</Button></div></section>}
      {editor && configuration && <AccessEditor key={editor === "new" ? "new" : editor.user_id} member={editor === "new" ? null : editor} base={base} configuration={configuration} disabled={disabled} onClose={() => setEditor(null)} onSaved={() => { setEditor(null); reload(); }} />}
    </>}
    <section className="panel stack gap-3"><h2>Role permissions</h2><p className="small muted">Roles apply within a workspace. Read-only access prevents changes regardless of role. Research focus access controls which content a member can access.</p><div className="table-wrap"><table><thead><tr><th>Role</th><th>Capabilities</th></tr></thead><tbody>
      <tr><td>Viewer</td><td>Read content in granted audiences and view available configuration.</td></tr>
      <tr><td>Analyst</td><td>Viewer access, plus create research and submit insights for review.</td></tr>
      <tr><td>Operator</td><td>Analyst access, plus manage agents, tools, connectors, schedules and knowledge.</td></tr>
      <tr><td>Admin</td><td>Operator access, plus manage workspace settings, members, roles and audience grants.</td></tr>
    </tbody></table></div><p className="small muted">Custom token scopes and workspace policies can further restrict access. At least one writable administrator must remain. Account-wide read-only restrictions cannot be removed here.</p></section>
    {allowed && <InvestmentReviewAccess />}
  </div>;
}
function AccessEditor({ member, base, configuration, disabled, onClose, onSaved }: {
  member: Member | null; base: string; configuration: WorkspaceConfiguration; disabled: boolean; onClose: () => void; onSaved: () => void;
}) {
  const { toast } = useApp();
  const [name, setName] = useState(""); const [email, setEmail] = useState("");
  const [role, setRole] = useState(member?.role ?? "viewer");
  const [readOnly, setReadOnly] = useState(member?.read_only ?? false);
  const [all, setAll] = useState(member ? member.audiences === null : false);
  const [audiences, setAudiences] = useState<string[]>(member?.audiences ?? [configuration.settings.default_audience]);
  const [saving, setSaving] = useState(false); const [error, setError] = useState(""); const inFlight = useRef(false);
  return <form className="panel stack gap-3" aria-label={member ? "Edit member access" : "Add member"} onSubmit={async (e) => {
    e.preventDefault(); if (inFlight.current || disabled) return;
    inFlight.current = true; setSaving(true); setError("");
    const access = { role, read_only: readOnly, audiences: all ? null : audiences };
    try {
      if (member) await api.put(`${base}/${encodeURIComponent(member.user_id)}`, { user_id: member.user_id, ...access });
      else await api.post(base, { name: name.trim(), email: email.trim().toLowerCase(), ...access });
      toast(member ? "Member access updated" : "Member added. They can sign in with configured email or Google sign-in.", "ok"); onSaved();
    } catch (e) { setError(friendly(e)); }
    finally { inFlight.current = false; setSaving(false); }
  }}>
    <h2>{member ? `Edit access for ${member.name || member.email}` : "Add member"}</h2>
    {!member && <><p className="small muted">Enter an existing account’s email, or provide a name and email to create an account. This grants access without sending an invitation.</p><label>Email<input autoFocus type="email" required maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} disabled={disabled || saving} /></label><label>Name (required for a new account)<input maxLength={160} value={name} onChange={(e) => setName(e.target.value)} disabled={disabled || saving} /></label></>}
    <fieldset disabled={disabled || saving} className="stack gap-3"><legend className="sr-only">Access permissions</legend>
      <label>Role<SelectField aria-label="Role" autoFocus={Boolean(member)} value={role} onValueChange={selectedValue => setRole(selectedValue)}>{roles.map((r) => <SelectOption key={r} value={r}>{r}</SelectOption>)}</SelectField></label>
      <label className="row"><input type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} />Workspace read-only</label>
      {member?.account_read_only && <p className="small muted">This account is read-only across all workspaces. Changing its workspace role will not lift that restriction.</p>}
      <label className="row"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />All configured audiences</label>
      {!all && <div className="stack"><span>Audience grants</span>{configuration.settings.audiences.map((a) => <label className="row" key={a.id}><input type="checkbox" checked={audiences.includes(a.id)} onChange={(e) => setAudiences(e.target.checked ? [...audiences, a.id] : audiences.filter((id) => id !== a.id))} />{a.name}</label>)}</div>}
    </fieldset>
    {error && <p role="alert" className="error-box">{error}</p>}
    <div className="row"><Button type="submit" disabled={disabled || saving}>{saving ? "Saving…" : member ? "Save access" : "Add member"}</Button><Button type="button" variant="ghost" disabled={saving} onClick={onClose}>Cancel</Button></div>
  </form>;
}
