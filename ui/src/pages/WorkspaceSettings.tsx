import { appPath } from "../appPath";
import { SelectField, SelectOption } from "../components/SelectField";
import { productViewName } from "../product";
import { ConsoleLink } from "../components/ConsoleLink";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api, ApiError, friendly } from "../api";
import { useApp } from "../context";
import { Button } from "../components/ui/button";
import { type WorkspaceConfiguration, type WorkspaceSettings as Settings } from "../workspace";

import WorkspaceCatalog from "./WorkspaceCatalog";
import WorkspaceDelivery from "./WorkspaceDelivery";

interface Revision { version: number; based_on: number; settings: Settings; change_note: string; activated: boolean; created_by: string }

export default function WorkspaceSettings() {
  const { configuration: initial, toast, workspaceChange, me } = useApp();
  const [config, setConfig] = useState(initial);
  const [text, setText] = useState(() => JSON.stringify(initial?.settings, null, 2));
  const [name, setName] = useState(initial?.workspace.name ?? "");
  const [description, setDescription] = useState(initial?.workspace.description ?? "");
  const [archiveConfirmed, setArchiveConfirmed] = useState(false);
  const [stale, setStale] = useState(false);
  const [note, setNote] = useState("");
  const [draft, setDraft] = useState<Revision | null>(null);
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [error, setError] = useState("");
  const [working, setBusy] = useState(false);
  const busy = working || Boolean(workspaceChange);
  const inFlight = useRef(false);
  const base = `/workspaces/${config?.workspace.id}`;
  const canManage = Boolean(config?.permissions.manage_settings);
  async function load() {
    const fresh = await api.get<WorkspaceConfiguration>(`${base}/configuration`);
    if (config && fresh.revision !== config.revision) {
      setStale(true); setDraft(null);
      setError("Shared settings changed. Reload before saving or publishing your changes.");
    }
    setConfig(fresh);
    if (fresh.permissions.manage_settings) {
      const history = await api.get<Revision[]>(`${base}/configuration/revisions`);
      setRevisions(history);
    }
  }
  useEffect(() => { if (canManage) load().catch((e) => setError(friendly(e))); }, []);
  async function perform(fn: () => Promise<void>, configurationMutation = false) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true); setError("");
    try { await fn(); } catch (e) {
      if (configurationMutation && e instanceof ApiError && e.status === 409) {
        setStale(true); setDraft(null);
        setError("Shared settings changed. Your edits are still shown below. Reload the active settings before saving again.");
      } else setError(friendly(e));
    } finally { inFlight.current = false; setBusy(false); }
  }
  function edit(next: Settings) { setText(JSON.stringify(next, null, 2)); setDraft(null); }
  let settings: Settings | null = null;
  try {
    const candidate = JSON.parse(text);
    if (candidate && typeof candidate === "object" && Array.isArray(candidate.audiences) && Array.isArray(candidate.views)
      && candidate.audiences.every((a: any) => a && typeof a.id === "string" && typeof a.name === "string")
      && candidate.views.every((v: any) => v && typeof v.capability === "string" && typeof v.label === "string" && typeof v.enabled === "boolean")
      && Array.isArray(candidate.entity_types) && candidate.entity_types.every((t: any) => t && typeof t.id === "string" && typeof t.name === "string" && typeof t.plural === "string"
        && t.fields && typeof t.fields === "object" && !Array.isArray(t.fields) && Object.values(t.fields).every((field: any) => field && typeof field === "object" && !Array.isArray(field)))
      && candidate.publication && typeof candidate.publication.review_required === "boolean") settings = candidate;
  } catch { /* editable advanced JSON may be incomplete */ }
  if (!config) return <p role="alert">Workspace configuration is unavailable. <a href={appPath("/workspaces")}>Choose workspace</a></p>;
  return <div className="workspace-settings stack gap-5">
    <div className="row between"><div><h1>Workspace settings</h1><p className="muted">{config.workspace.name} · Shared by every member · active revision {config.revision}</p></div><a href={appPath("/workspaces")}>All workspaces</a></div>
    {!config.workspace.runtime_ready && <div className="panel stack gap-3"><h2>Finish workspace setup</h2><p>Review and publish the shared configuration, then open this workspace for research. Starting does not collect sources, publish findings or send notifications.</p>{canManage ? <Button disabled={busy || stale || Boolean(draft) || text !== JSON.stringify(config.settings, null, 2)} onClick={() => perform(async () => { await api.post(`${base}/activate-runtime`, { expected_version: config.revision }); await load(); window.dispatchEvent(new Event("fundthesia:configuration-updated")); toast("Workspace research is ready", "ok"); }, true)}>Start workspace research</Button> : <p className="small muted">A workspace administrator can finish setup.</p>}</div>}
    {error && <p className="error-box" role="alert">{error}</p>}
    {stale && <Button variant="outline" onClick={() => window.location.reload()}>Reload shared settings</Button>}
    {canManage && <section className="panel stack gap-3"><h2>Workspace details</h2><label>Name<input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} disabled={busy} /></label><label>Description<textarea value={description} onChange={(e) => setDescription(e.target.value)} maxLength={4000} disabled={busy} /></label><Button variant="outline" disabled={busy || !name.trim()} onClick={() => perform(async () => { await api.patch(base, { name, description }); await load(); toast("Workspace details saved", "ok"); })}>Save workspace details</Button></section>}
    <section className="panel stack gap-4"><h2>Shared configuration</h2><p className="small muted">Workspace capabilities, record types and publication policy belong here. Detailed agents, prompts and research tools have separate ownership in Research configuration.{me?.permissions?.includes("console:access") && me.permissions.includes("console:view_agents") && <> <ConsoleLink to="/admin/agents">Open Research configuration</ConsoleLink>.</>}</p><p className="small muted">Saving creates a draft. Publishing changes the active settings for everyone. Running work keeps its pinned versions.</p>
      <fieldset disabled={!canManage || busy || stale} className="stack gap-4">
        {settings?.runtime && Boolean(config.runtime_options?.agents.length) && <label>Default research assistant<SelectField aria-label="Default research assistant" value={`${settings.runtime.default_pack}/${settings.runtime.default_agent}`} onValueChange={selectedValue => { const selected = config.runtime_options!.agents.find((agent) => agent.id === selectedValue); if (selected) edit({ ...settings!, runtime: { ...settings!.runtime!, default_pack: selected.pack, default_agent: selected.agent_id, monitor_preset: settings!.runtime!.default_pack === selected.pack ? settings!.runtime!.monitor_preset : null } }); }}>{config.runtime_options!.agents.map((agent) => <SelectOption key={agent.id} value={agent.id}>{agent.name}</SelectOption>)}</SelectField></label>}
        {settings?.runtime && <label>Default monitoring workflow<SelectField aria-label="Default monitoring workflow" value={settings.runtime.monitor_preset ?? ""} onValueChange={selectedValue => edit({ ...settings!, runtime: { ...settings!.runtime!, monitor_preset: selectedValue || null } })}><SelectOption value="">Choose a workflow explicitly when running research</SelectOption>{config.runtime_options?.presets?.filter((preset) => preset.pack === settings!.runtime!.default_pack).map((preset) => <SelectOption key={preset.id} value={preset.preset_id}>{preset.name}</SelectOption>)}</SelectField></label>}
        {settings?.runtime && <label>Default portfolio fund<SelectField aria-label="Default portfolio fund" value={settings.runtime.portfolio_fund ?? ""} onValueChange={selectedValue => edit({ ...settings!, runtime: { ...settings!.runtime!, portfolio_fund: selectedValue || null } })}><SelectOption value="">Choose a fund explicitly when viewing holdings</SelectOption>{config.runtime_options?.funds?.map((fund) => <SelectOption key={fund.id} value={fund.id}>{fund.name}</SelectOption>)}</SelectField></label>}
        {settings?.audiences && <section><h3>Research focuses</h3><p className="small muted">Define teams and research variations here, then grant them to members below. A research focus controls content and presentation; access roles control what a member may do. Keep existing identifiers stable when renaming a research focus.</p>{settings.audiences.map((a, index) => <div className="panel stack gap-3" key={index}>
          <label>Identifier<input aria-label={`Audience ${index + 1} identifier`} value={a.id} onChange={(e) => edit({ ...settings!, audiences: settings!.audiences.map((v, i) => i === index ? { ...v, id: e.target.value } : v), default_audience: settings!.default_audience === a.id ? e.target.value : settings!.default_audience })} /></label>
          <label>Display name<input aria-label={`Audience ${index + 1} name`} value={a.name} onChange={(e) => edit({ ...settings!, audiences: settings!.audiences.map((v, i) => i === index ? { ...v, name: e.target.value } : v) })} /></label>
          <label>Presentation<SelectField aria-label={`Audience ${index + 1} presentation`} value={a.presentation ?? "generic"} onValueChange={selectedValue => edit({ ...settings!, audiences: settings!.audiences.map((value, i) => i === index ? { ...value, presentation: selectedValue as "generic" | "investment" | "technical" } : value) })}><SelectOption value="generic">General research</SelectOption><SelectOption value="investment">Fund research</SelectOption><SelectOption value="technical">Technical research</SelectOption></SelectField></label>
          <label className="row"><input type="checkbox" aria-label={`Audience ${index + 1} model comparisons`} checked={a.model_comparisons ?? false} onChange={(e) => edit({ ...settings!, audiences: settings!.audiences.map((value, i) => i === index ? { ...value, model_comparisons: e.target.checked } : value) })} />Enable AI model quality and price comparisons</label>
          <label>Description<textarea aria-label={`Audience ${index + 1} description`} value={a.description} maxLength={2000} onChange={(e) => edit({ ...settings!, audiences: settings!.audiences.map((v, i) => i === index ? { ...v, description: e.target.value } : v) })} /></label>
          <label>Insight types (comma separated; empty includes all)<input aria-label={`Audience ${index + 1} insight types`} defaultValue={(a.insight_types ?? []).join(", ")} key={`types-${a.id}-${JSON.stringify(a.insight_types)}`} onBlur={(e) => edit({ ...settings!, audiences: settings!.audiences.map((v, i) => i === index ? { ...v, insight_types: e.target.value.split(",").map((t) => t.trim()).filter(Boolean) } : v) })} /></label>
          <label>Technical research categories (one per line: lane: type, type)<textarea aria-label={`Audience ${index + 1} radar lanes`} defaultValue={Object.entries(a.lanes ?? {}).map(([lane, types]) => `${lane}: ${types.join(", ")}`).join("\n")} key={`lanes-${a.id}-${JSON.stringify(a.lanes)}`} onBlur={(e) => { const lanes = Object.fromEntries(e.target.value.split("\n").filter((line) => line.trim()).map((line) => { const [lane, ...types] = line.split(":"); return [lane.trim(), types.join(":").split(",").map((t) => t.trim()).filter(Boolean)]; })); edit({ ...settings!, audiences: settings!.audiences.map((v, i) => i === index ? { ...v, lanes } : v) }); }} /></label>
          <label>Minimum priority for briefings and digests<SelectField aria-label={`Audience ${index + 1} minimum tier`} value={a.minimum_tier ?? "medium"} onValueChange={selectedValue => edit({ ...settings!, audiences: settings!.audiences.map((v, i) => i === index ? { ...v, minimum_tier: selectedValue as "critical" | "high" | "medium" | "low" } : v) })}>{["critical", "high", "medium", "low"].map((tier) => <SelectOption key={tier} value={tier}>{tier}</SelectOption>)}</SelectField></label>
          {(["en", "de"] as const).map((language) => <label key={language}>Digest headings ({language}, one per line; empty uses presentation defaults)<textarea aria-label={`Audience ${index + 1} digest headings ${language}`} defaultValue={a.digest_sections?.[language]?.join("\n") ?? ""} key={`headings-${a.id}-${language}-${JSON.stringify(a.digest_sections?.[language])}`} onBlur={(e) => { const headings = e.target.value.split("\n").map((h) => h.trim()).filter(Boolean); const sections = { ...a.digest_sections }; if (headings.length) sections[language] = headings; else delete sections[language]; edit({ ...settings!, audiences: settings!.audiences.map((v, i) => i === index ? { ...v, digest_sections: sections } : v) }); }} /></label>)}
          <Button variant="ghost" disabled={settings!.audiences.length === 1} onClick={() => { const remaining = settings!.audiences.filter((_, i) => i !== index); if (!remaining.length) return; edit({ ...settings!, audiences: remaining, default_audience: a.id === settings!.default_audience ? remaining[0].id : settings!.default_audience }); }}>Remove</Button>
        </div>)}<Button variant="outline" onClick={() => { let n = 1; while (settings!.audiences.some((a) => a.id === `audience_${n}`)) n++; edit({ ...settings!, audiences: [...settings!.audiences, { id: `audience_${n}`, name: "New audience", description: "" }] }); }}>Add audience</Button>
          <label>Default audience<SelectField aria-label="Default audience" value={settings.default_audience} onValueChange={selectedValue => edit({ ...settings!, default_audience: selectedValue })}>{settings.audiences.map((a) => <SelectOption key={a.id} value={a.id}>{a.name}</SelectOption>)}</SelectField></label>
        </section>}
        {settings?.entity_types && <section className="stack gap-3"><h3>Entity types and fields</h3><p className="small muted">Use stable identifiers and change labels to rename them. Entity history is retained when a type or field is removed.</p>
          {settings.entity_types.map((type, index) => <div key={index} className="panel stack gap-3"><div className="row">
            <label>Type identifier<input value={type.id} disabled={config.settings.entity_types.some((t) => t.id === type.id)} onChange={(e) => edit({ ...settings!, entity_types: settings!.entity_types.map((t, i) => i === index ? { ...t, id: e.target.value } : t) })} /></label>
            <label>Type name<input value={type.name} onChange={(e) => edit({ ...settings!, entity_types: settings!.entity_types.map((t, i) => i === index ? { ...t, name: e.target.value } : t) })} /></label>
            <label>Plural name<input value={type.plural} onChange={(e) => edit({ ...settings!, entity_types: settings!.entity_types.map((t, i) => i === index ? { ...t, plural: e.target.value } : t) })} /></label>
            <Button variant="ghost" onClick={() => edit({ ...settings!, entity_types: settings!.entity_types.filter((_, i) => i !== index) })}>Remove type</Button>
          </div>{Object.entries(type.fields).map(([key, raw], fieldIndex) => {
            const field = raw as Record<string, any>;
            const change = (nextKey: string, next: Record<string, unknown>) => {
              const fields = Object.fromEntries(Object.entries(type.fields).map(([oldKey, value]) => oldKey === key ? [nextKey, next] : [oldKey, value]));
              edit({ ...settings!, entity_types: settings!.entity_types.map((t, i) => i === index ? { ...t, fields } : t) });
            };
            return <div className="row" key={fieldIndex}><label>Field identifier<input value={key} disabled={Boolean(config.settings.entity_types.find((t) => t.id === type.id)?.fields[key])} onChange={(e) => change(e.target.value, field)} /></label>
              <label>Field label<input value={field.title ?? key} onChange={(e) => change(key, { ...field, title: e.target.value })} /></label>
              <label>Value type<SelectField aria-label="Value type" value={field.type ?? "string"} onValueChange={selectedValue => change(key, { ...field, type: selectedValue })}>{[["string", "Text"], ["number", "Number"], ["integer", "Whole number"], ["boolean", "Yes / no"], ["array", "List"], ["object", "Object"]].map(([value, label]) => <SelectOption key={value} value={value}>{label}</SelectOption>)}</SelectField></label>
              <label className="row"><input type="checkbox" checked={field.required === true} disabled={Array.isArray(field.required)} onChange={(e) => change(key, { ...field, required: e.target.checked })} />Required</label>
              <Button variant="ghost" onClick={() => edit({ ...settings!, entity_types: settings!.entity_types.map((t, i) => i === index ? { ...t, fields: Object.fromEntries(Object.entries(t.fields).filter(([fieldKey]) => fieldKey !== key)) } : t) })}>Remove field</Button>
            </div>;
          })}<Button variant="outline" onClick={() => { let n = 1; while (`field_${n}` in type.fields) n++; edit({ ...settings!, entity_types: settings!.entity_types.map((t, i) => i === index ? { ...t, fields: { ...t.fields, [`field_${n}`]: { type: "string", title: "New field", required: false } } } : t) }); }}>Add field</Button></div>)}
          <Button variant="outline" onClick={() => { let n = 1; while (settings!.entity_types.some((t) => t.id === `entity_${n}`)) n++; edit({ ...settings!, entity_types: [...settings!.entity_types, { id: `entity_${n}`, name: "New entity type", plural: "New entities", fields: {} }] }); }}>Add entity type</Button>
        </section>}
        {settings?.views && <section className="stack"><h3>Sections</h3><p className="small muted">Section names are consistent across all workspaces. Enable the sections relevant to your research.</p>{settings.views.map((v, i) => <div className="row" key={v.capability}><label className="row"><input type="checkbox" checked={v.enabled} disabled={v.enabled && settings!.views.filter((v) => v.enabled).length === 1} onChange={(e) => { const views = settings!.views.map((x, j) => j === i ? { ...x, enabled: e.target.checked } : x); const enabled = views.filter((x) => x.enabled); if (!enabled.length) return; edit({ ...settings!, views, landing_capability: enabled.some((x) => x.capability === settings!.landing_capability) ? settings!.landing_capability : enabled[0].capability }); }} />{productViewName(v.capability)}</label></div>)}
          {Boolean(config.available_views?.some((view) => !settings.views.some((existing) => existing.capability === view.capability))) && <label>Add a view<SelectField aria-label="Add workspace view" value="" onValueChange={selectedValue => { const selected = config.available_views?.find((view) => view.capability === selectedValue); if (!selected) return; edit({ ...settings!, views: [...settings!.views, { capability: selected.capability, label: productViewName(selected.capability), enabled: true }] }); }}><SelectOption value="">Choose a supported view</SelectOption>{config.available_views?.filter((view) => !settings.views.some((existing) => existing.capability === view.capability)).map((view) => <SelectOption key={view.capability} value={view.capability}>{productViewName(view.capability)}</SelectOption>)}</SelectField></label>}
          {settings.entity_types.map((type, index) => {
            const options = type.research ?? { metrics: [], sections: [] };
            const sections = options.sections ?? [];
            const update = (research: typeof options) => edit({ ...settings!, entity_types: settings!.entity_types.map((value, i) => i === index ? { ...value, research } : value) });
            return <section key={type.id} className="panel stack gap-3" aria-label={`${type.name} research panels`}><h4>{type.name} research panels</h4><p className="small muted">Choose optional panels for this record type. Every record opens in Directory. New types start with no specialized panels.</p>
              <label>Metrics for {type.name}<input aria-label={`Metrics for ${type.name}`} defaultValue={options.metrics?.join(", ") ?? ""} placeholder="Metric identifiers, separated by commas" key={JSON.stringify(options.metrics)} onBlur={(e) => update({ ...options, metrics: e.target.value.split(",").map((value) => value.trim()).filter(Boolean) })} /></label>
              <div className="row">{["metrics", "contributors", "moves", "contracts", "exposure", "talent", "identities", "affiliations", "financials"].map((panel) => <label key={panel} className="row"><input type="checkbox" aria-label={`${type.name} ${panel} panel`} checked={sections.includes(panel)} onChange={(e) => update({ ...options, sections: e.target.checked ? [...sections, panel] : sections.filter((value) => value !== panel) })} />{panel}</label>)}</div>
            </section>;
          })}
          <label>Landing view<SelectField aria-label="Landing view" value={settings.landing_capability} onValueChange={selectedValue => edit({ ...settings!, landing_capability: selectedValue })}>{settings.views.filter((v) => v.enabled).map((v) => <SelectOption key={v.capability} value={v.capability}>{productViewName(v.capability)}</SelectOption>)}</SelectField></label>
        </section>}
        {settings?.publication && <label className="row"><input type="checkbox" checked={settings.publication.review_required} onChange={(e) => edit({ ...settings!, publication: { ...settings!.publication, review_required: e.target.checked } })} />Require independent review before publishing an insight</label>}
        {settings?.publication && <label className="row"><input type="checkbox" checked={settings.publication.scheduled_publication} onChange={(e) => edit({ ...settings!, publication: { ...settings!.publication, scheduled_publication: e.target.checked } })} />Allow scheduled monitoring to publish verified insights under the review policy</label>}
        {settings?.operations && <section className="stack gap-3"><h3>Operating limits</h3><label>Monthly workspace budget (USD)<input type="number" min="0" step="0.01" value={settings.operations.monthly_budget_usd ?? ""} onChange={(e) => edit({ ...settings!, operations: { ...settings!.operations, monthly_budget_usd: e.target.value === "" ? null : Number(e.target.value) } })} /><span className="small muted">Blank adds no workspace ceiling. Deployment limits still apply.</span></label>
          <label>Raw source retention (days)<input type="number" min="1" step="1" value={settings.operations.retention_days ?? ""} onChange={(e) => edit({ ...settings!, operations: { ...settings!.operations, retention_days: e.target.value === "" ? null : Number(e.target.value) } })} /><span className="small muted">Controls raw ingested source payloads. Published insights and private chats keep their separate lifecycles.</span></label></section>}
        {settings && (() => { const ap = settings.agent_planning ?? { required_planning: true, plan_nudge_limit: null, goal_max_turns: null, goal_budget_usd: null };
          const set = (patch: Partial<typeof ap>) => edit({ ...settings!, agent_planning: { ...ap, ...patch } });
          const num = (v: string) => v === "" ? null : Number(v);
          return <section className="stack gap-3"><h3>Agent plans and goals</h3>
            <label className="row"><input type="checkbox" checked={ap.required_planning} onChange={(e) => set({ required_planning: e.target.checked })} /> Agents configured to plan must write a plan for non-trivial tasks</label>
            <label>Times an agent is sent back to close open plan steps (per turn)<input type="number" min="0" max="5" step="1" value={ap.plan_nudge_limit ?? ""} onChange={(e) => set({ plan_nudge_limit: num(e.target.value) })} /><span className="small muted">Blank uses each agent's setting (usually 2).</span></label>
            <label>Default goal turn limit<input type="number" min="1" max="20" step="1" value={ap.goal_max_turns ?? ""} onChange={(e) => set({ goal_max_turns: num(e.target.value) })} /><span className="small muted">Blank uses 6 turns.</span></label>
            <label>Default goal cost limit (USD)<input type="number" min="0" max="50" step="0.5" value={ap.goal_budget_usd ?? ""} onChange={(e) => set({ goal_budget_usd: num(e.target.value) })} /><span className="small muted">Blank uses $3. Workspace and deployment budgets still apply.</span></label>
          </section>; })()}
        <details><summary>Advanced shared configuration</summary><p className="small muted">Includes entity types, descriptions, views, publication and operating preferences. The server validates all references before saving.</p><textarea aria-label="Shared configuration JSON" rows={24} className="mono w-full" value={text} onChange={(e) => { setText(e.target.value); setDraft(null); }} /></details>
        <label>Change note<input value={note} onChange={(e) => { setNote(e.target.value); setDraft(null); }} maxLength={2000} /></label>
        {canManage && <Button disabled={!settings || busy || stale} onClick={() => perform(async () => {
          const saved = await api.post<Revision>(`${base}/configuration/drafts`, { based_on: config.revision, settings, change_note: note });
          setDraft(saved); toast(`Saved configuration draft revision ${saved.version}`, "ok");
        }, true)}>Save configuration draft</Button>}
      </fieldset>
      {draft && <div className="panel stack"><h3>Review revision {draft.version}</h3><p>{draft.change_note || "No change note"}</p><pre className="mono overflow-auto max-h-96">{JSON.stringify(draft.settings, null, 2)}</pre><Button disabled={busy || stale} onClick={() => perform(async () => {
        await api.post(`${base}/configuration/revisions/${draft.version}/activate`, { expected_version: config.revision });
        // A fresh document updates every consumer and clears the prior workspace view.
        window.location.reload();
      }, true)}>Publish shared settings</Button></div>}
    </section>
    {canManage && <WorkspaceCatalog workspaceId={config.workspace.id} />}
    {canManage && <WorkspaceDelivery workspaceId={config.workspace.id} revision={config.revision} audiences={config.settings.audiences} />}
    {canManage && <><section className="panel stack"><h2>Revision history</h2>{revisions.map((r) => <div className="row between" key={r.version}><span>Revision {r.version} · {r.version === config.revision ? "active" : r.activated ? "previously active" : "draft"} · {r.change_note}</span><Button variant="outline" disabled={busy || r.version === config.revision} onClick={() => { edit(r.settings); setNote(`Restore settings from revision ${r.version}`); }}>Use as new draft</Button></div>)}</section>
      <section className="panel stack gap-3"><h2>Members & access</h2><p className="small muted">Add members and manage workspace roles, read-only access and research focus access in one place.</p><Button asChild variant="outline"><ConsoleLink to="/admin/users">Manage members & access</ConsoleLink></Button></section>
      <section className="panel stack gap-3"><h2>Archive workspace</h2><p className="small muted">Archiving stops workspace access. Settings, insights and private work are retained; an administrator can restore the workspace.</p><label className="row"><input type="checkbox" checked={archiveConfirmed} onChange={(e) => setArchiveConfirmed(e.target.checked)} disabled={busy} />I want to archive this workspace for all members</label><Button variant="outline" disabled={busy || !archiveConfirmed} onClick={() => perform(async () => { await api.post(`${base}/status`, { status: "archived" }); window.location.assign(appPath("/workspaces")); })}>Archive workspace</Button></section></>}
  </div>;
}
