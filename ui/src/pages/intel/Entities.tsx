import { ResearchAction } from "../../components/intel/ResearchAction";
import { SelectField, SelectOption } from "../../components/SelectField";
import { ResourceManager } from "../../components/ResourceManager";
import { FinancialMetrics } from "../../components/investments/FinancialMetrics";
import { DirectoryResearch } from "../../components/intel/DirectoryResearch";
import { EntityResearch } from "../../components/intel/EntityResearch";
import { viewLabel, type ResearchPanels } from "../../workspace";
import { useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { api, ApiError, friendly } from "../../api";
import { Empty, Loading, PageHead } from "../../components/ui";
import { Button } from "../../components/ui/button";
import { useApp } from "../../context";
import { useApi, useQueryParam } from "../../hooks";

interface Field { type?: string; title?: string; description?: string; required?: boolean | string[]; enum?: unknown[]; [key: string]: unknown }
interface EntityType { id: string; name: string; plural: string; fields: Record<string, Field>; research?: ResearchPanels }
interface Entity { id: string; kind: string; name: string; status: string; fields: Record<string, unknown>; revision: string; historical_metadata?: boolean }
interface EntityCollection { total?: number; offset?: number; next_offset?: number | null; entities: Entity[]; entity_types: EntityType[]; configuration_revision: number; permissions: { edit: boolean } }
interface EntityResponse extends Omit<EntityCollection, "entities"> { entity: Entity }
const statuses: Record<string, string> = { core: "Tracked", watch: "Watching", candidate: "Candidate", retired: "Retired" };
function display(value: unknown) { return value == null ? "–" : typeof value === "object" ? JSON.stringify(value) : String(value); }
function inputValue(value: unknown) { return value == null ? "" : typeof value === "object" ? JSON.stringify(value, null, 2) : String(value); }

function EntityEditor({ entity, types, configurationRevision, onClose, onSaved }: { entity?: Entity; types: EntityType[]; configurationRevision: number; onClose: () => void; onSaved: (entity: Entity) => void }) {
  const [kind, setKind] = useState(entity?.kind ?? types[0]?.id ?? "");
  const [name, setName] = useState(entity?.name ?? "");
  const [id, setId] = useState(entity?.id ?? `${types[0]?.id ?? "entity"}:${crypto.randomUUID().slice(0, 8)}`);
  const [status, setStatus] = useState(entity?.status ?? "watch");
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(Object.entries(entity?.fields ?? {}).map(([key, value]) => [key, inputValue(value)])));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [stale, setStale] = useState(false);
  const inFlight = useRef(false);
  const type = types.find((t) => t.id === kind);
  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (inFlight.current || stale || !type) return;
    inFlight.current = true; setBusy(true); setError("");
    try {
      const fields: Record<string, unknown> = {};
      for (const [key, schema] of Object.entries(type.fields)) {
        const value = values[key] ?? "";
        if (!value.trim()) continue;
        fields[key] = schema.type === "boolean" ? value === "true" : ["number", "integer"].includes(schema.type ?? "") ? Number(value)
          : ["array", "object"].includes(schema.type ?? "") ? JSON.parse(value) : value;
      }
      const body = { name, kind, status, fields, configuration_revision: configurationRevision };
      const result = entity ? await api.put<EntityResponse>(`/intel/entities/${encodeURIComponent(entity.id)}`, { ...body, expected_revision: entity.revision })
        : await api.post<EntityResponse>("/intel/entities", { ...body, id });
      onSaved(result.entity);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) { setStale(true); setError("The entity or its settings changed. Your edits are still shown; reload the entity before saving again."); }
      else setError(e instanceof SyntaxError ? "Enter valid JSON in the object or list fields." : friendly(e));
    } finally { inFlight.current = false; setBusy(false); }
  }
  return <section className="panel stack gap-3" aria-label={entity ? "Edit shared entity" : "Create shared entity"}>
    <div className="row between"><h2>{entity ? "Edit entity" : "New entity"}</h2><Button variant="ghost" disabled={busy} onClick={onClose}>Close</Button></div>
    <p className="small muted">Entity details are shared with every workspace member. Saving retains the entity's history.</p>
    {error && <p role="alert" className="error-box">{error}</p>}
    <form onSubmit={save} className="stack gap-3"><fieldset disabled={busy || stale} className="stack gap-3">
      <label>Entity type<SelectField aria-label="Entity type" value={kind} disabled={Boolean(entity)} onValueChange={selectedValue => { setKind(selectedValue); setId(`${selectedValue}:${crypto.randomUUID().slice(0, 8)}`); setValues({}); }}>{types.map((t) => <SelectOption key={t.id} value={t.id}>{t.name}</SelectOption>)}</SelectField></label>
      <label>Name<input value={name} required maxLength={200} onChange={(e) => setName(e.target.value)} /></label>
      {!entity && <details><summary>Advanced: record identifier</summary><label>Identifier<input aria-label="Identifier" value={id} required maxLength={200} onChange={(e) => setId(e.target.value)} /><span className="small muted">Stable reference beginning with {kind}:; it stays the same after a rename. Generated automatically; change only when an integration requires a particular reference.</span></label></details>}
      <label>Tracking status<SelectField aria-label="Tracking status" value={status} onValueChange={selectedValue => setStatus(selectedValue)}>{Object.entries(statuses).map(([value, label]) => <SelectOption key={value} value={value}>{label}</SelectOption>)}</SelectField></label>
      {Object.entries(type?.fields ?? {}).map(([key, schema]) => <label key={key}>{schema.title ?? key}{schema.required === true ? " *" : ""}
        {schema.type === "boolean" ? <SelectField aria-label={schema.title ?? key} value={values[key] ?? ""} required={schema.required === true} onValueChange={selectedValue => setValues({ ...values, [key]: selectedValue })}><SelectOption value="">Not set</SelectOption><SelectOption value="true">Yes</SelectOption><SelectOption value="false">No</SelectOption></SelectField>
          : schema.enum ? <SelectField aria-label={schema.title ?? key} value={values[key] ?? ""} required={schema.required === true} onValueChange={selectedValue => setValues({ ...values, [key]: selectedValue })}><SelectOption value="">Not set</SelectOption>{schema.enum.map((value) => <SelectOption key={String(value)} value={String(value)}>{String(value)}</SelectOption>)}</SelectField>
          : ["array", "object"].includes(schema.type ?? "") ? <textarea rows={4} value={values[key] ?? ""} required={schema.required === true} onChange={(e) => setValues({ ...values, [key]: e.target.value })} />
          : <input type={["number", "integer"].includes(schema.type ?? "") ? "number" : "text"} step={schema.type === "integer" ? "1" : "any"} value={values[key] ?? ""} required={schema.required === true} onChange={(e) => setValues({ ...values, [key]: e.target.value })} />}
        {schema.description && <span className="small muted">{schema.description}</span>}
      </label>)}
      <Button type="submit" disabled={busy || stale || !type || !name.trim()}>Save shared entity</Button>
    </fieldset></form>
    {stale && <Button variant="outline" onClick={() => window.location.reload()}>Reload shared entity</Button>}
  </section>;
}

export default function Entities() {
  const { asOf, readOnly, configuration } = useApp();
  const [kind] = useQueryParam("kind");
  const [query] = useQueryParam("q", "", true);
  const [params, setParams] = useSearchParams();
  const offset = Math.max(0, Number(params.get("offset")) || 0);
  const search = new URLSearchParams();
  if (kind) search.set("kind", kind);
  if (query) search.set("q", query);
  if (offset) search.set("offset", String(offset));
  search.set("limit", "50");
  const { data, error, reload } = useApi<EntityCollection>(`/intel/entities?${search}`);
  function filter(name: string, value: string) {
    setParams(previous => { const next = new URLSearchParams(previous); next.delete("offset"); if (value) next.set(name, value); else next.delete(name); return next; }, { replace: name === "q" });
  }
  function page(offset: number) { setParams(previous => { const next = new URLSearchParams(previous); if (offset) next.set("offset", String(offset)); else next.delete("offset"); return next; }); }
  const [creating, setCreating] = useState(false);
  const navigate = useNavigate();
  const types = data?.entity_types ?? [];
  const list = data?.entities ?? [];
  const columns = Object.entries(types.find((t) => t.id === kind)?.fields ?? {}).slice(0, 4);
  const canEdit = Boolean(data?.permissions.edit) && !asOf && !readOnly;
  const title = viewLabel(configuration, "entities", "Directory");
  return <div className="stack gap-4"><PageHead title={title} sub="The people, organizations and other subjects tracked by this workspace." />
    <details><summary>Advanced record management</summary><ResourceManager resource="entities" label="directory record" allowCreate={false} /></details>
    <div className="directory-toolbar">
      <label>Entity type<SelectField aria-label="Entity type" value={kind} onValueChange={selectedValue => filter("kind", selectedValue)}><SelectOption value="">All types</SelectOption>{types.map((t) => <SelectOption key={t.id} value={t.id}>{t.plural}</SelectOption>)}</SelectField></label>
      <label>Search directory<input value={query} onChange={(e) => filter("q", e.target.value)} placeholder="Name or identifier" /></label>
      {canEdit && <Button onClick={() => setCreating(true)} disabled={!types.length || creating}>Add to directory</Button>}
    </div>
    {!data ? <Loading error={error} /> : <>
    {creating && <EntityEditor types={types} configurationRevision={data.configuration_revision} onClose={() => setCreating(false)} onSaved={(entity) => { setCreating(false); reload(); navigate(`/intel/entities/${encodeURIComponent(entity.id)}`); }} />}
    {!list.length ? <Empty>No directory entries match. {canEdit ? "Create an entity using a configured workspace type." : "An authorized member can add tracked entities."}</Empty> : <section className="panel table-wrap"><table><thead><tr><th>Name</th><th>Type</th><th>Status</th>{columns.map(([key, field]) => <th key={key}>{field.title ?? key}</th>)}</tr></thead><tbody>{list.map((entity) => <tr key={entity.id}><td><Link title={entity.id} to={`/intel/entities/${encodeURIComponent(entity.id)}`}>{entity.name}</Link></td><td>{types.find((t) => t.id === entity.kind)?.name ?? entity.kind}</td><td>{statuses[entity.status] ?? entity.status}</td>{columns.map(([key]) => <td key={key}>{display(entity.fields[key])}</td>)}</tr>)}</tbody></table></section>}
    {kind && types.find(type => type.id === kind)?.research?.sections?.some(section => ["contracts", "talent"].includes(section)) && <DirectoryResearch key={kind} kind={kind} />}
    <div className="row between" aria-label="Directory pages"><span className="small muted">{data.total ?? list.length} matching records{list.length > 0 && ` · Showing ${offset + 1}–${offset + list.length}`}</span><div className="row"><Button variant="outline" disabled={!offset} onClick={() => page(Math.max(0, offset - 50))}>Previous</Button><Button variant="outline" disabled={data.next_offset == null} onClick={() => page(data.next_offset!)}>Next</Button></div></div>
    </>}
  </div>;
}

export function EntityDetail() {
  const [financialParams] = useSearchParams();
  const { entityId = "" } = useParams();
  const { asOf, readOnly } = useApp();
  const { data, error, reload } = useApi<EntityResponse>(`/intel/entities/${encodeURIComponent(entityId)}`);
  const [editing, setEditing] = useState(false);
  if (!data) return <Loading error={error} />;
  const entity = data.entity;
  const type = data.entity_types.find((t) => t.id === entity.kind);
  const canEdit = data.permissions.edit && !asOf && !readOnly && Boolean(type);
  return <div className="stack gap-4"><Link to="/intel/entities">← Directory</Link><PageHead title={entity.name} sub={`${type?.name ?? entity.kind} · ${statuses[entity.status] ?? entity.status}`} />
    <div className="row"><ResearchAction selection={{ origin_type: "record", origin_id: entity.id }} /><Link className="btn" to={`/intel/watch?create=finding&entity=${encodeURIComponent(entity.id)}`}>Monitor this record</Link></div>
    <details><summary>Stable record reference</summary><p className="small mono muted">{entity.id}</p></details>
    <details><summary>Advanced record management</summary><ResourceManager resource="entities" label="directory record" selectedId={entity.id} allowCreate={false} /></details>
    {canEdit && !editing && <Button variant="outline" onClick={() => setEditing(true)}>Edit shared entity</Button>}
    {editing && <EntityEditor key={entity.id} entity={entity} types={data.entity_types} configurationRevision={data.configuration_revision} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); reload(); }} />}
    <EntityResearch key={entity.id} entityId={entity.id} />
    <details className="panel stack"><summary>Record details</summary>{Array.from(new Set([...Object.keys(type?.fields ?? {}), ...Object.keys(entity.fields)])).map((key) => <div key={key} className="row between"><span>{type?.fields[key]?.title ?? key}</span><span className="break-words text-right">{display(entity.fields[key])}</span></div>)}{!Object.keys(type?.fields ?? {}).length && !Object.keys(entity.fields).length && <p className="muted">This entity type has no configured custom fields.</p>}</details>
    {asOf && !entity.historical_metadata && <p className="muted small">This older entity has no saved custom-field snapshot for the selected date.</p>}
    {type?.research?.sections?.includes("financials") && <FinancialMetrics entityId={entity.id} fundId={financialParams.get("fund") ?? undefined} />}
    <p className="small muted">Entity metadata is shared workspace configuration. Research conversations and unpublished insights remain private.</p>
  </div>;
}
