import { SelectField, SelectOption } from "../SelectField";
import { LineListInput } from "../ui/LineListInput";
import { useEffect, useState } from "react";
import { readableName } from "../../product";

type Values = Record<string, unknown>;
interface Property { type?: string; title?: string; description?: string; secret?: boolean; default?: unknown; enum?: unknown[]; items?: Property; minimum?: number; maximum?: number }
export interface ConnectorType { type: string; name: string; description: string; config_schema: { properties?: Record<string, Property>; required?: string[] } }
export function connectionDefaults(type?: ConnectorType) {
  return Object.fromEntries(Object.entries(type?.config_schema.properties ?? {}).filter(([, field]) => !field.secret && field.default !== undefined).map(([key, field]) => [key, field.default]));
}
function JsonSetting({ label, value, onChange, objectOnly = false }: { label: string; value: unknown; onChange: (value: unknown) => void; objectOnly?: boolean }) {
  const serialized = JSON.stringify(value ?? {}, null, 2);
  const [draft, setDraft] = useState(serialized);
  useEffect(() => setDraft(serialized), [serialized]);
  return <label>{label}<textarea rows={4} className="mono" value={draft} onChange={(event) => {
    setDraft(event.target.value);
    try { const parsed: unknown = JSON.parse(event.target.value); if (objectOnly && (!parsed || typeof parsed !== "object" || Array.isArray(parsed))) { event.target.setCustomValidity("Settings must be a JSON object."); return; } event.target.setCustomValidity(""); onChange(parsed); }
    catch { event.target.setCustomValidity("Enter valid JSON before saving."); }
  }} /></label>;
}
export function ConnectionSettings({ type, config, secrets, stored, onChange, title = "Connection settings" }: { title?: string; type?: ConnectorType; config: Values; secrets: Values; stored: string[]; onChange: (config: Values, secrets: Values) => void }) {
  const properties: Record<string, Property> = type?.config_schema.properties ?? Object.fromEntries(stored.map((key) => [key, { type: "string", secret: true }]));
  const required = type?.config_schema.required ?? [];
  const publicFields = Object.entries(properties).filter(([, field]) => !field.secret);
  const secretFields = Object.entries(properties).filter(([, field]) => field.secret);
  const setting = (key: string, value: unknown) => onChange({ ...config, [key]: value }, secrets);
  return <div className="configuration-fields"><h4>{title}</h4>{type?.description && <p className="small muted">{type.description}</p>}
    {publicFields.map(([key, field]) => {
      const label = field.title ?? readableName(key);
      const value = config[key] ?? field.default;
      return <div key={key}>{field.type === "object" || (field.type === "array" && field.items?.type !== "string") ? <JsonSetting label={label} value={value ?? (field.type === "array" ? [] : {})} onChange={(next) => setting(key, next)} />
        : <label>{label}{field.enum ? <SelectField aria-label={label} required={required.includes(key)} value={String(value ?? "")} onValueChange={selectedValue => setting(key, selectedValue)}><SelectOption value="">Choose…</SelectOption>{field.enum.map((choice) => <SelectOption key={String(choice)} value={String(choice)}>{readableName(String(choice))}</SelectOption>)}</SelectField>
          : field.type === "boolean" ? <input type="checkbox" checked={Boolean(value)} onChange={(event) => setting(key, event.target.checked)} />
          : field.type === "array" ? <LineListInput required={required.includes(key)} rows={4} placeholder="One value per line" value={Array.isArray(value) ? value as string[] : []} onChange={(next) => setting(key, next)} />
          : <input required={required.includes(key)} type={["number", "integer"].includes(field.type ?? "") ? "number" : "text"} step={field.type === "integer" ? 1 : "any"} min={field.minimum} max={field.maximum} value={String(value ?? "")} onChange={(event) => { const next = { ...config }; if (event.target.value === "") delete next[key]; else next[key] = ["number", "integer"].includes(field.type ?? "") ? Number(event.target.value) : event.target.value; onChange(next, secrets); }} />}</label>}
        {field.description && <p className="small muted">{field.description}</p>}</div>;
    })}
    {secretFields.length > 0 && <><h4>Credentials</h4><p className="small muted">Stored credentials are encrypted. Blank fields keep existing values; select Remove to clear one.</p>{secretFields.map(([key, field]) => <div key={key}><label>{field.title ?? readableName(key)}{stored.includes(key) && <span className="badge">Stored</span>}<input type="password" autoComplete="new-password" disabled={secrets[key] === null} required={required.includes(key) && !stored.includes(key)} value={String(secrets[key] ?? "")} onChange={(event) => { const next = { ...secrets }; if (event.target.value) next[key] = event.target.value; else delete next[key]; onChange(config, next); }} /></label>{stored.includes(key) && <label className="row"><input type="checkbox" checked={secrets[key] === null} onChange={(event) => { const next = { ...secrets }; if (event.target.checked) next[key] = null; else delete next[key]; onChange(config, next); }} />Remove stored credential</label>}</div>)}</>}
    <details><summary>Advanced connection settings</summary><p className="small muted">Additional provider settings. Credentials belong in the encrypted fields above.</p><JsonSetting label="Settings (JSON)" objectOnly value={config} onChange={(value) => { if (value && typeof value === "object" && !Array.isArray(value)) onChange(value as Values, secrets); }} /></details>
  </div>;
}
