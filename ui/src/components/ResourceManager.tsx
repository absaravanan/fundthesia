import { SelectField, SelectOption } from "./SelectField";
import { SyncHistory } from "./SyncHistory";
import { LineListInput } from "./ui/LineListInput";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api, friendly } from "../api";
import { useApp } from "../context";
import { useApi } from "../hooks";
import { Button } from "./ui/button";
import { ConfigurationEditor } from "./admin/ConfigurationEditor";
import { ConnectionSettings, connectionDefaults, type ConnectorType } from "./admin/ConnectionSettings";
import { readableName } from "../product";

type Values = Record<string, unknown>;
interface ManagedRecord { id: string; name: string; values: Values; revision: string; archived: boolean; editable: boolean; reason?: string; status?: string; version?: number; active?: boolean; toggle?: boolean; credentials?: string[] }
interface Field { key: string; label: string; type: string; default: unknown; choices: string[]; required: boolean; immutable: boolean }
interface Catalog { permissions: { edit: boolean; reason: string; required_role: string }; fields: Field[]; items: ManagedRecord[]; note: string; connector_types?: ConnectorType[]; schedule_targets?: { kind: string; id: string; name: string; description: string; schema: ConnectorType["config_schema"] }[] }
const CONFIG_KINDS: Record<string, string> = { agents: "agent", "model-settings": "model_profile", instructions: "prompt", skills: "skill", workflows: "preset", rules: "rules", "insight-types": "insight_type" };

/** A shared, permission-aware management workflow; records retain their native lifecycle. */
export function ResourceManager({ resource, label, selectedId, initialOpen = false, allowCreate = true }: { resource: string; label: string; selectedId?: string; initialOpen?: boolean; allowCreate?: boolean }) {
  const { asOf, readOnly, toast, tokenValue, me } = useApp();
  const [createRequested, setCreateRequested] = useState(false);
  const [open, setOpen] = useState(initialOpen);
  const [archived, setArchived] = useState(false);
  const [query, setQuery] = useState("");
  const collection = useApi<Catalog>(open ? `/manage/${resource}` : null);
  const [editing, setEditing] = useState<{ item: ManagedRecord | null; values: Values; json: Record<string, string> } | null>(null);
  const [confirm, setConfirm] = useState<{ item: ManagedRecord; action: "archive" | "restore" | "enable" | "disable" } | null>(null);
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState<ManagedRecord | null>(null);
  const pending = useRef(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState<{ configuration_draft?: string; report_draft?: string } | null>(null);
  const catalog = collection.data;
  const roleAllowed = resource === "reports" ? ["analyst", "operator", "admin"].includes(me?.role ?? "") : ["operator", "admin"].includes(me?.role ?? "");
  const locked = readOnly || Boolean(asOf) || !roleAllowed || Boolean(catalog && !catalog.permissions.edit);
  const reason = asOf ? "Historical view: return to live to make changes." : readOnly ? "This account has read-only access." : catalog?.permissions.reason || (!roleAllowed ? `Your role is ${me?.role ?? "Viewer"}. Editing requires ${resource === "reports" ? "Analyst, Operator or Admin" : "Operator or Admin"} access.` : "");
  useEffect(() => { setEditing(null); setConfirm(null); setSaved(null); setError(""); }, [resource, tokenValue, asOf]);
  function edit(item: ManagedRecord | null) {
    if (!catalog) return;
    const values = item ? { ...item.values } : Object.fromEntries(catalog.fields.map((field) => [field.key, field.default]));
    values.secrets = {};
    const json = Object.fromEntries(catalog.fields.filter((field) => ["json", "secret_json"].includes(field.type)).map((field) => [field.key, JSON.stringify(values[field.key] ?? field.default, null, 2)]));
    setEditing({ item, values, json }); setConfirm(null); setError(""); setSaved(null);
  }
  useEffect(() => { if (createRequested && catalog) { if (!locked) edit(null); setCreateRequested(false); } }, [createRequested, catalog, locked]);
  async function mutate(action: () => Promise<{ configuration_draft?: string; report_draft?: string }>) {
    if (pending.current || locked) return;
    pending.current = true; setBusy(true); setError("");
    try { const result = await action(); setSaved(result); setEditing(null); setConfirm(null); collection.reload(); window.dispatchEvent(new Event("fi:resources")); window.dispatchEvent(new Event("fi:conversations")); toast("Changes saved", "ok"); }
    catch (exception) { setError(friendly(exception)); }
    finally { pending.current = false; setBusy(false); }
  }
  const items = (catalog?.items ?? []).filter((item) => item.archived === archived && (!selectedId || item.id === selectedId || item.values.id === selectedId || item.values.ticker === selectedId) && `${item.name} ${item.id}`.toLowerCase().includes(query.toLowerCase()));
  return <section className="management-panel no-print" aria-label={`Manage ${label}`}>
    <div className="row between"><div className="row">{allowCreate && <Button disabled={locked || busy} title={reason} onClick={() => { setOpen(true); setCreateRequested(true); }}>Create {label}</Button>}<Button variant="outline" aria-expanded={open} onClick={() => setOpen(!open)}>Manage existing</Button></div><span className="small muted">{allowCreate ? "Create · Edit · Archive · Restore" : "Edit · Archive · Restore"}</span></div>
    {reason && <p className="permission-notice" role="note">{reason} <Link to="/workspace/settings">Workspace access details →</Link></p>}
    {open && <div className="management-body stack gap-3">
      {!catalog ? <div role={collection.error ? "alert" : "status"}>{collection.error ?? "Loading management controls…"}{collection.error && <Button onClick={collection.reload}>Retry</Button>}</div> : <>
        <p className="small muted">{catalog.note}</p>{editing?.item?.credentials?.length ? <p className="small muted">Encrypted credentials stored: {editing.item.credentials.join(", ")}. Their values are never displayed.</p> : null}
        <div className="row between"><span className="small muted">Manage existing records</span><div className="row"><button aria-pressed={!archived} onClick={() => setArchived(false)}>Current</button><button aria-pressed={archived} onClick={() => setArchived(true)}>Archived</button></div><input type="search" aria-label={`Find ${label} to manage`} placeholder="Find a record…" value={query} onChange={(event) => setQuery(event.target.value)} /></div>
        {error && <div role="alert" className="error-box">{error}</div>}
        {saved?.configuration_draft && <p role="status">Configuration draft saved. <Link to={`/workspace/settings?configuration=${encodeURIComponent(saved.configuration_draft)}#research-configuration`}>Review and activate →</Link></p>}
        {saved?.report_draft && <p role="status">Report draft saved. <Link to={`/intel/reports/${encodeURIComponent(saved.report_draft)}`}>Open report →</Link></p>}
        {editing && <form className="panel configuration-fields" onSubmit={(event) => { event.preventDefault();
          let values = { ...editing.values };
          try { for (const [key, value] of Object.entries(editing.json)) values[key] = JSON.parse(value); } catch { setError("Enter valid JSON in the structured fields."); return; }
          mutate(() => editing.item ? api.put(`/manage/${resource}/${encodeURIComponent(editing.item.id)}`, { values, expected_revision: editing.item.revision }) : api.post(`/manage/${resource}`, { values }));
        }}><h3>{editing.item ? `Edit ${editing.item.name}` : `Create ${label}`}</h3><fieldset disabled={busy || locked} className="configuration-fields">
          {catalog.fields.map((field) => {
            if (resource === "schedules" && field.key === "target") return <label key={field.key}>Workflow or source connection<select required value={String(editing.values.target ?? "")} onChange={(event) => setEditing({ ...editing, values: { ...editing.values, target: event.target.value }, json: { ...editing.json, target_args: "{}" } })}><option value="">Choose…</option>{catalog.schedule_targets?.filter((target) => target.kind === editing.values.target_kind).map((target) => <option key={target.id} value={target.id}>{target.name}</option>)}</select></label>;
            if (resource === "schedules" && field.key === "target_args") {
              const target = catalog.schedule_targets?.find((target) => target.kind === editing.values.target_kind && target.id === editing.values.target);
              if (target) return <ConnectionSettings key={`${target.kind}:${target.id}`} title="Automation inputs" type={{ type: target.id, name: target.name, description: target.description, config_schema: target.schema }} config={JSON.parse(editing.json.target_args ?? "{}")} secrets={{}} stored={[]} onChange={(config) => setEditing({ ...editing, json: { ...editing.json, target_args: JSON.stringify(config) } })} />;
            }
            const immutable = Boolean(editing.item && field.immutable);
            const set = (value: unknown) => setEditing({ ...editing, values: { ...editing.values, [field.key]: value }, ...(resource === "connectors" && field.key === "type" ? { json: { ...editing.json, config: JSON.stringify(connectionDefaults(catalog.connector_types?.find((type) => type.type === value))), secrets: "{}" } } : {}) });
            if (resource === "connectors" && field.key === "secrets") return null;
            if (resource === "connectors" && field.key === "config") return <ConnectionSettings key={String(editing.values.type)} type={catalog.connector_types?.find((type) => type.type === editing.values.type)} config={JSON.parse(editing.json.config ?? "{}")} secrets={JSON.parse(editing.json.secrets ?? "{}")} stored={editing.item?.credentials ?? []} onChange={(config, secrets) => setEditing({ ...editing, json: { ...editing.json, config: JSON.stringify(config), secrets: JSON.stringify(secrets) } })} />;
            if (field.key === "body" && CONFIG_KINDS[resource]) return <ConfigurationEditor key={field.key} kind={CONFIG_KINDS[resource]} value={editing.json.body ?? "{}"} onChange={(body) => setEditing({ ...editing, json: { ...editing.json, body } })} readOnly={busy || locked} />;
            return <label key={field.key}>{field.label}
              {field.type === "boolean" ? <input type="checkbox" checked={Boolean(editing.values[field.key])} onChange={(event) => set(event.target.checked)} /> : field.type === "lines" ? <LineListInput rows={3} required={field.required} value={Array.isArray(editing.values[field.key]) ? editing.values[field.key] as string[] : []} onChange={set} /> : field.type === "select" ? <SelectField aria-label={field.label} value={String(editing.values[field.key] ?? "")} required={field.required} disabled={immutable} onValueChange={selectedValue => set(selectedValue)}>{!field.choices.includes(String(editing.values[field.key] ?? "")) && <SelectOption value={String(editing.values[field.key] ?? "")}>{String(editing.values[field.key] ?? "Choose…")}</SelectOption>}{field.choices.map((value) => <SelectOption key={value} value={value}>{readableName(value)}</SelectOption>)}</SelectField>
                : ["json", "secret_json"].includes(field.type) ? field.type === "secret_json" ? <input type="password" autoComplete="new-password" value={editing.json[field.key] ?? "{}"} onChange={(event) => setEditing({ ...editing, json: { ...editing.json, [field.key]: event.target.value } })} /> : <textarea className="mono" rows={6} required={field.required} disabled={immutable} value={editing.json[field.key] ?? "{}"} onChange={(event) => setEditing({ ...editing, json: { ...editing.json, [field.key]: event.target.value } })} />
                : field.type === "textarea" ? <textarea rows={field.key === "body" ? 16 : 4} required={field.required} value={String(editing.values[field.key] ?? "")} onChange={(event) => set(event.target.value)} />
                : <input type={["number", "password", "url"].includes(field.type) ? field.type : "text"} step="any" required={field.required} disabled={immutable} value={String(editing.values[field.key] ?? "")} onChange={(event) => set(field.type === "number" ? event.target.value === "" ? null : Number(event.target.value) : event.target.value)} />}
            </label>;
          })}
          <div className="row"><Button type="submit">{busy ? "Saving…" : CONFIG_KINDS[resource] || resource === "reports" ? "Save draft" : "Save changes"}</Button><Button variant="ghost" type="button" onClick={() => setEditing(null)}>Cancel</Button></div>
        </fieldset></form>}
        {confirm && <div className="panel stack gap-3" role="alertdialog" aria-label={`${confirm.action} record`}><h3>{confirm.action === "archive" ? "Archive" : confirm.action === "enable" ? "Enable" : confirm.action === "disable" ? "Disable" : CONFIG_KINDS[resource] ? "Copy to a new draft" : "Restore"} {confirm.item.name}?</h3><p className="small muted">{confirm.action === "archive" ? "The record is retained with its history. Referenced records and past executions remain available." : confirm.action === "enable" ? "This connection becomes available for configured agents and automations. No sync or tool call is started by this action." : confirm.action === "disable" ? "Future discovery and scheduled source updates stop using this connection. Saved research and history are retained." : CONFIG_KINDS[resource] ? "This creates a new draft for review; it does not activate an old configuration directly." : ["connectors", "mcp-servers", "schedules"].includes(resource) ? "Sources and automations return disabled. Resume them explicitly when ready." : "The record returns to the current list with its retained history."}</p><div className="row"><Button disabled={busy || locked} onClick={() => mutate(() => api.post(`/manage/${resource}/${encodeURIComponent(confirm.item.id)}/${confirm.action}`, { expected_revision: confirm.item.revision }))}>{busy ? "Saving…" : "Confirm"}</Button><Button variant="ghost" disabled={busy} onClick={() => setConfirm(null)}>Cancel</Button></div></div>}

        {resource === "connectors" && history && <div className="panel stack gap-2"><div className="row between"><span className="small muted">{history.name}</span><Button variant="ghost" onClick={() => setHistory(null)}>Close</Button></div><SyncHistory connectionId={String(history.id)} /></div>}
        <div className="table-wrap management-records"><table><thead><tr><th>Record</th><th>Status</th><th>Actions</th></tr></thead><tbody>{items.map((item) => <tr key={item.id}><td>{item.name}{item.version != null && <span className="small muted"> · v{item.version}</span>}</td><td>{item.status ?? (item.archived ? "Archived" : item.active !== undefined ? item.active ? "Enabled" : "Disabled" : "Current")}</td><td><div className="row">{item.toggle && !item.archived && <Button variant="outline" disabled={locked || busy || !item.editable} onClick={() => { setConfirm({ item, action: item.active ? "disable" : "enable" }); setEditing(null); }}>{item.active ? "Disable" : "Enable"}</Button>}{resource === "connectors" && <Button variant="outline" aria-pressed={history?.id === item.id} onClick={() => setHistory(history?.id === item.id ? null : item)}>History</Button>}{!item.archived && <Button variant="outline" disabled={locked || busy || !item.editable} title={reason || item.reason} onClick={() => edit(item)}>Edit</Button>}<Button variant="outline" disabled={locked || busy || !item.editable} title={reason || item.reason} onClick={() => { setConfirm({ item, action: item.archived ? "restore" : "archive" }); setEditing(null); }}>{item.archived ? CONFIG_KINDS[resource] ? "Copy to draft" : "Restore" : "Archive"}</Button></div>{!item.editable && !locked && <p className="small muted">{item.reason}</p>}</td></tr>)}</tbody></table>{!items.length && <p className="small muted">No {archived ? "archived " : ""}records match.</p>}</div>
      </>}
    </div>}
  </section>;
}
