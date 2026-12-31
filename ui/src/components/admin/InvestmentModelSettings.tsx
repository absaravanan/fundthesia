import { useEffect, useRef, useState } from "react";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
import type { WorkspaceConfiguration, WorkspaceSettings } from "../../workspace";
import { Loading } from "../ui";

const templates = [
  { id: "equity_multiple/v1" as const, label: "Equity multiple", description: "Bear, base and bull earnings/share cases with isolated sensitivities." },
  { id: "equity_fcff_dcf/v1" as const, label: "FCFF DCF", description: "Dated unlevered cash flows, terminal growth, discount rate and equity bridge." },
];
type Method = typeof templates[number]["id"];
interface Draft { version: number; based_on: number; settings: WorkspaceSettings }

export function InvestmentModelSettings() {
  const { configuration, readOnly, asOf } = useApp();
  const base = `/workspaces/${configuration?.workspace.id}`;
  const data = useApi<WorkspaceConfiguration>(configuration ? `${base}/configuration` : null);
  const [enabled, setEnabled] = useState<Method[]>([]), [draft, setDraft] = useState<Draft | null>(null);
  const [busy, setBusy] = useState(false), [error, setError] = useState("");
  const [sharedCap, setSharedCap] = useState(""), [privateCap, setPrivateCap] = useState(""), [minimum, setMinimum] = useState("");
  function resetLimits(settings: WorkspaceSettings) { const limits = settings.investment?.monitor_limits; setSharedCap(limits?.max_active_shared?.toString() ?? ""); setPrivateCap(limits?.max_active_private_per_member?.toString() ?? ""); setMinimum(limits?.minimum_interval_minutes?.toString() ?? ""); }
  function optionalInteger(value: string, min: number, max: number) { if (!value.trim()) return null; const result = Number(value); if (!Number.isInteger(result) || result < min || result > max) throw new Error(`Enter a whole number from ${min} to ${max}, or leave the limit blank.`); return result; }
  const lock = useRef(false);
  useEffect(() => { setEnabled(data.data?.settings.investment?.enabled_valuation_templates ?? []); if (data.data) resetLimits(data.data.settings); setDraft(null); }, [data.data?.revision]);
  const canManage = !!data.data?.permissions.manage_settings && !readOnly && !asOf;
  if (!configuration?.settings.views.some(view => view.capability === "portfolio" && view.enabled)) return null;
  async function perform(action: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true; setBusy(true); setError("");
    try { await action(); } catch (e) { setError(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  return <section className="panel stack" aria-label="Valuation model settings"><h2>Valuation models</h2>
    <p className="small muted">Choose methods for new model revisions and calculations. Disabling a method preserves authorized saved models and results. These settings do not grant source or portfolio access, start jobs, or publish research.</p>
    {!data.data ? <Loading error={data.error} /> : <>
      <fieldset className="stack border-0 p-0 m-0" disabled={!canManage || busy || !!draft}>
        {templates.map(template => <label className="stack" key={template.id}><span><input type="checkbox" checked={enabled.includes(template.id)} onChange={event => setEnabled(old => event.target.checked ? [...old, template.id] : old.filter(id => id !== template.id))} />{template.label}</span><span className="small muted">{template.description}</span></label>)}
        <h3>Structured monitor limits</h3><p className="small muted">Caps apply to new activations. Existing active records and saved history remain. The minimum automatic interval coalesces source-change checks; explicit Evaluate actions remain available. Blank fields add no extra restriction.</p>
        <label>Maximum active shared monitors<input type="number" min={1} max={10000} step={1} value={sharedCap} onChange={event => setSharedCap(event.target.value)} /></label>
        <label>Maximum active private monitors per member<input type="number" min={1} max={10000} step={1} value={privateCap} onChange={event => setPrivateCap(event.target.value)} /></label>
        <label>Minimum automatic interval (minutes)<input type="number" min={2} max={1440} step={1} value={minimum} onChange={event => setMinimum(event.target.value)} /></label>
      </fieldset>
      {!canManage && <p className="small muted">A writable workspace administrator can change investment settings in the live view.</p>}
      {canManage && !draft && <button type="button" disabled={busy} onClick={() => void perform(async () => { const current = data.data!; const monitor_limits = { max_active_shared: optionalInteger(sharedCap, 1, 10000), max_active_private_per_member: optionalInteger(privateCap, 1, 10000), minimum_interval_minutes: optionalInteger(minimum, 2, 1440) }; setDraft(await api.post<Draft>(`${base}/configuration/drafts`, { based_on: current.revision, settings: { ...current.settings, investment: { ...current.settings.investment, enabled_valuation_templates: enabled, monitor_limits } }, change_note: "Update valuation methods and structured monitor limits" })); })}>Save investment settings draft</button>}
      {draft && <section className="card stack" aria-label="Investment settings draft"><h3>Review investment settings draft</h3><p>Enabled methods: {templates.filter(template => enabled.includes(template.id)).map(template => template.label).join(", ") || "None"}.</p><p>Active shared cap: {sharedCap || "Unconfigured"} · Private cap per member: {privateCap || "Unconfigured"} · Minimum automatic interval: {minimum ? `${minimum} minutes` : "Unconfigured"}.</p><p className="small muted">Publishing applies this selection workspace-wide. New work checks both its pinned configuration and the current selection. Saved records keep their original inputs. Other workspace settings are retained from configuration revision {draft.based_on}.</p><div className="row"><button type="button" disabled={busy || !canManage} onClick={() => void perform(async () => { await api.post(`${base}/configuration/revisions/${draft.version}/activate`, { expected_version: draft.based_on }); setDraft(null); data.reload(); window.dispatchEvent(new Event("fundthesia:configuration-updated")); })}>Publish investment settings</button><button type="button" disabled={busy} onClick={() => setDraft(null)}>Keep draft inactive</button></div></section>}
      <button type="button" disabled={busy} onClick={() => void perform(async () => { const current = await api.get<WorkspaceConfiguration>(`${base}/configuration`); data.setData(current); setEnabled(current.settings.investment?.enabled_valuation_templates ?? []); resetLimits(current.settings); setDraft(null); })}>Reload active investment settings</button>
    </>}{error && <p role="alert">{error}</p>}
  </section>;
}
