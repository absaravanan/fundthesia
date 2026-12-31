import { SelectField, SelectOption } from "../../components/SelectField";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { ArrowDownRight, ArrowUpRight, Coins, Download, RefreshCw } from "lucide-react";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
import { Loading, PageHead, Section, Tabs } from "../../components/ui";
import "./usage.css";

type Metrics = { calls: number; cost_usd: number; tokens: number; input_tokens: number; output_tokens: number; cached_tokens: number; reasoning_tokens: number; cache_hits: number; successes: number; success_rate: number | null; cost_per_success: number | null; avg_latency_ms: number | null; failure_cost_usd: number; provider_cost_usd: number; estimated_cost_usd: number; legacy_calls: number; unknown_mode_calls: number; missing_usage_calls: number };
type Group = Metrics & { key: string | null };
type Ledger = { recorded_cost_usd: number; settled_usd: number; legacy_usd: number; reserved_usd: number; uncertain_usd: number; committed_usd: number };
type Insight = { title: string; detail: string; action: string; dimension: string | null; key: string | null };
type Overview = { budget_remaining?: { remaining_usd: number; period: string; hard: boolean } | null; start: string; end: string; mode: string; totals: Metrics; previous: Metrics; visible_totals: Metrics; private_calls: number; daily: { day: string; cost_usd: number; tokens: number; calls: number }[]; groups: Record<string, Group[]>; insights: Insight[]; ledger: Ledger; research: { completed_runs: number; cost_usd: number; cost_per_completed_run: number | null }; month: Ledger & { forecast_usd: number | null; assumption: string } };
type Call = { id: string; ts: string; model: string; role: string; agent: string | null; workflow: string | null; step: string | null; source: string | null; run_id: string | null; prompt_ref: string; batch_id: string | null; input_tokens: number; output_tokens: number; cached_tokens: number; reasoning_tokens: number; cost_usd: number; cost_source: string; cache_hit: boolean; outcome: string; latency_ms: number; activity_mode: string | null; usage_observed: boolean | null; price_snapshot: Record<string, string | number> | null };
type Budget = { id: string; scope: string; scope_key: string; period: string; cap_usd: number; spent_usd: number; action: string; degrade_to: string | null; hard: boolean; from_workspace_settings: boolean };
type Settings = { alerts_enabled: boolean; alert_percent: number; budgets: Budget[] };
const dimensions: Record<string, string> = { provider: "Provider", model: "Model", family: "Model family", agent: "Agent", workflow: "Workflow", step: "Step", source: "Source", run_id: "Run / chat execution", prompt_ref: "Prompt version", activity_mode: "Activity mode", outcome: "Outcome" };
const money = (v: number | null | undefined) => v == null ? "Unknown" : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 4 }).format(v);
const count = (v: number) => new Intl.NumberFormat("en-US").format(v);
const percent = (v: number | null) => v == null ? "—" : `${(v * 100).toFixed(1)}%`;
const blankCap = { scope: "global", scope_key: "*", period: "month", cap_usd: "", action: "skip_llm", degrade_to: "" };
function exportCsv(rows: Group[], dimension: string) {
  const headers = ["key", "cost_usd", "calls", "input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens", "success_rate", "avg_latency_ms"] as const;
  const csv = [headers.join(","), ...rows.map((r) => headers.map((key) => {
    let value = String(r[key] ?? "");
    if (/^[=+\-@\t\r]/.test(value)) value = `'${value}`;
    return `"${value.replaceAll('"', '""')}"`;
  }).join(","))].join("\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8;" }));
  const link = document.createElement("a"); link.href = url; link.download = `usage-${dimension}.csv`; link.click(); URL.revokeObjectURL(url);
}

export default function Usage() {
  const { me, tokenValue } = useApp();
  if (!me?.permissions?.includes("console:view_usage")) return <><PageHead title="Usage & costs" /><div className="panel">Workspace admin access required.</div></>;
  return <UsagePage key={`${tokenValue}:${me.workspace_id}`} />;
}

function UsagePage() {
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState("overview");
  const range = params.get("range") ?? "7";
  const start = params.get("start") ?? "", end = params.get("end") ?? "";
  const mode = params.get("mode") ?? "all";
  const dimension = params.get("by") ?? "model";
  const selected = params.get("key");
  const offset = Math.max(0, Number(params.get("offset")) || 0);
  const validDates = range !== "custom" || (!!start && !!end && start <= end);
  const query = new URLSearchParams({ days: ["1", "7", "30"].includes(range) ? range : "7", mode });
  if (range === "custom" && validDates) {
    query.set("start", `${start}T00:00:00Z`);
    const until = new Date(`${end}T00:00:00Z`); until.setUTCDate(until.getUTCDate() + 1); query.set("end", until.toISOString());
  }
  const resource = useApi<Overview>(validDates ? `/admin/usage?${query}` : null);
  const callsQuery = new URLSearchParams(query);
  callsQuery.set("offset", String(offset));
  if (selected !== null && dimensions[dimension]) { callsQuery.set("dimension", dimension); if (selected !== "__unattributed__") callsQuery.set("key", selected); }
  const calls = useApi<{ total: number; items: Call[] }>(validDates && tab === "overview" ? `/admin/usage/calls?${callsQuery}` : null);
  function change(values: Record<string, string | null>) {
    setParams((old) => { const next = new URLSearchParams(old); next.delete("offset"); for (const [key, value] of Object.entries(values)) { if (value === null) next.delete(key); else next.set(key, value); } return next; });
  }
  function drill(by: string, key: string | null) { change({ by, key: key ?? "__unattributed__" }); }
  const data = resource.data, totals = data?.totals;
  const groups = data?.groups[dimension] ?? [];
  const delta = totals && data ? totals.cost_usd - data.previous.cost_usd : 0;
  return <div className="usage-page stack">
    <PageHead title={<span className="row gap-2"><Coins size={25} />Usage & costs</span>} sub="Understand spending, find expensive work, and control your workspace budget." right={<button onClick={() => { resource.reload(); calls.reload(); }} className="row gap-2"><RefreshCw size={14} />Refresh</button>} />
    <Tabs tabs={[["overview", "Overview"], ["settings", "Settings"]]} value={tab} onChange={setTab} />
    {tab === "settings" ? <UsageSettings /> : <>
      <div className="usage-controls panel">
        <label>Period<SelectField aria-label="Period" value={range} onValueChange={selectedValue => change({ range: selectedValue })}><SelectOption value="1">Today</SelectOption><SelectOption value="7">Last 7 days</SelectOption><SelectOption value="30">Last 30 days</SelectOption><SelectOption value="custom">Custom dates</SelectOption></SelectField></label>
        {range === "custom" && <><label>From<input type="date" value={start} onChange={(e) => change({ start: e.target.value })} /></label><label>Through<input type="date" value={end} min={start} onChange={(e) => change({ end: e.target.value })} /></label></>}
        <label>Activity<SelectField aria-label="Activity" value={mode} onValueChange={selectedValue => change({ mode: selectedValue, key: null })}><SelectOption value="all">All recorded activity</SelectOption><SelectOption value="live">Live</SelectOption><SelectOption value="demo">Demo</SelectOption><SelectOption value="replay">Replay</SelectOption><SelectOption value="cache_only">Cache only</SelectOption><SelectOption value="unknown">Historical / unknown</SelectOption></SelectField></label>
        <span className="small muted">Dates and comparisons use UTC.</span>
      </div>
      {!validDates ? <div className="empty">Choose a valid start and end date.</div> : !data || resource.loading ? <Loading error={resource.error} /> : <>
        <div className="usage-metrics">
          <Metric label="Recorded call cost" value={money(data.totals.cost_usd)} detail={<span className="row gap-2">{delta >= 0 ? <ArrowUpRight size={14} /> : <ArrowDownRight size={14} />}{money(Math.abs(delta))} {delta >= 0 ? "more" : "less"} than preceding period</span>} />
          <Metric label="Recorded tokens" value={count(data.totals.tokens)} detail={`${count(data.totals.input_tokens)} input · ${count(data.totals.output_tokens)} output`} />
          <Metric label="Calls" value={count(data.totals.calls)} detail={`${percent(data.totals.success_rate)} successful · ${count(data.totals.cache_hits)} app cache hits`} />
          <Metric label="Cost / completed research run" value={money(data.research.cost_per_completed_run)} detail={`${data.research.completed_runs} visible completed runs with linked calls`} />
        </div>
        {!data.totals.calls && <div className="panel empty">No calls recorded for this period and activity filter.</div>}
        <div className="usage-columns">
          <Section title="Daily cost"><div className="usage-chart" role="img" aria-label="Daily recorded call cost in USD">
            {data.daily.map((d) => <div className="usage-day" key={d.day} title={`${d.day}: ${money(d.cost_usd)} · ${count(d.tokens)} tokens · ${d.calls} calls`}>
              <div className="usage-bar" style={{ height: `${Math.max(d.cost_usd > 0 ? 2 : 0, d.cost_usd / Math.max(...data.daily.map((r) => r.cost_usd), 0.000001) * 100)}%` }} />
              <span>{d.day.slice(5)}</span>
            </div>)}
          </div><p className="small muted">Hover over a day for cost, tokens, and calls.</p></Section>
          <Section title="Accounting & forecast"><dl className="kv">
            <dt>Recorded ledger cost</dt><dd>{money(data.ledger.recorded_cost_usd)}</dd>
            <dt>Pending reservations</dt><dd>{money(data.ledger.reserved_usd)}</dd>
            <dt>Uncertain charges</dt><dd>{money(data.ledger.uncertain_usd)}</dd>
            <dt>Committed total</dt><dd>{money(data.ledger.committed_usd)}</dd>
            <dt>Current budget remaining</dt><dd>{data.budget_remaining ? `${money(data.budget_remaining.remaining_usd)} (${data.budget_remaining.period}${data.budget_remaining.hard ? ", hard" : ""})` : "Not configured"}</dd>
            <dt>Month-end forecast</dt><dd>{money(data.month.forecast_usd)}</dd>
          </dl><p className="small muted">Ledger and forecast include all activity modes. Reservations are counted once, by dispatch date; call costs use observation date.</p><p className="small muted">{data.month.assumption} Forecast starts after one elapsed day.</p></Section>
        </div>
        <Section title="Token & billing coverage"><div className="usage-coverage">
          <span><b>{count(data.totals.cached_tokens)}</b> cached input tokens</span><span><b>{count(data.totals.reasoning_tokens)}</b> reasoning tokens</span>
          <span><b>{money(data.totals.cost_per_success)}</b> per successful call</span><span><b>{money(data.totals.provider_cost_usd)}</b> provider reported</span><span><b>{money(data.totals.estimated_cost_usd)}</b> rate estimates</span>
        </div><p className="small muted">Cached tokens are included in input; reasoning is included in output. {data.totals.legacy_calls} historical calls lack usage provenance; {data.totals.missing_usage_calls} calls lack observed token usage; {data.totals.unknown_mode_calls} calls have unknown activity mode. Unknown usage is not assumed to be zero.</p></Section>
        <Section title="Useful insights"><div className="usage-insights">{data.insights.length ? data.insights.map((insight) => <article className="usage-insight" key={insight.title + insight.key}>
          <h3>{insight.title}</h3><p>{insight.detail}</p><p className="small muted">{insight.action}</p>
          {insight.dimension && <button onClick={() => insight.key === null ? change({ by: insight.dimension, key: null }) : drill(insight.dimension!, insight.key)}>Inspect {dimensions[insight.dimension]?.toLowerCase()}</button>}
        </article>) : <p className="muted">Insights appear as usage is recorded.</p>}</div></Section>
        <Section title="Cost breakdown" right={<button className="row gap-2" onClick={() => exportCsv(groups, dimension)} disabled={!groups.length}><Download size={14} />Export CSV</button>}>
          <div className="row gap-3"><label className="row gap-2">Group by<SelectField aria-label="Group by" value={dimension} onValueChange={selectedValue => change({ by: selectedValue, key: null })}>{Object.entries(dimensions).map(([key, label]) => <SelectOption key={key} value={key}>{label}</SelectOption>)}</SelectField></label></div>
          <p className="small muted">Breakdowns and call details include shared activity and your own private research. {count(data.private_calls)} other private calls contribute to workspace totals without exposing their attribution. Visible cost: {money(data.visible_totals.cost_usd)}.</p>
          <div className="table-scroll"><table><thead><tr><th>{dimensions[dimension]}</th><th className="n">Cost</th><th className="n">Visible share</th><th className="n">Calls</th><th className="n">Tokens</th><th className="n">Success</th><th className="n">Avg latency</th></tr></thead><tbody>{groups.map((g) => <tr key={g.key ?? "null"}><td><button className="usage-drill" onClick={() => drill(dimension, g.key)}>{g.key ?? "Unattributed / unknown"}</button></td><td className="n">{money(g.cost_usd)}</td><td className="n">{percent(data.visible_totals.cost_usd ? g.cost_usd / data.visible_totals.cost_usd : null)}</td><td className="n">{count(g.calls)}</td><td className="n">{count(g.tokens)}</td><td className="n">{percent(g.success_rate)}</td><td className="n">{g.avg_latency_ms == null ? "—" : `${(g.avg_latency_ms / 1000).toFixed(2)}s`}</td></tr>)}</tbody></table></div>
        </Section>
        <Section title="Model call details" right={selected !== null && <button onClick={() => change({ key: null })}>Clear {dimensions[dimension]} filter</button>}>
          {selected !== null && <p className="small">{dimensions[dimension]}: {selected === "__unattributed__" ? "Unattributed / unknown" : selected}</p>}
          {calls.loading || !calls.data ? <Loading error={calls.error} /> : <><div className="table-scroll"><table><thead><tr><th>Call / timestamp (UTC)</th><th>Model / attribution</th><th>Tokens</th><th>Outcome</th><th className="n">Cost</th></tr></thead><tbody>{calls.data.items.map((call) => <tr key={call.id}><td><details><summary>{call.ts.slice(0, 19).replace("T", " ")}</summary><p className="small mono">{call.id}</p><p className="small">{call.activity_mode ?? "Historical / unknown"} · {call.latency_ms}ms · {call.usage_observed === null ? "Legacy usage" : call.usage_observed ? "Usage observed" : call.cache_hit ? "Application cache" : "Usage unavailable"}</p><p className="small">Prompt: {call.prompt_ref}</p>{call.batch_id && <p className="small">Batch: {call.batch_id}</p>}{call.price_snapshot && <p className="small">Recorded estimate rates: {Object.entries(call.price_snapshot).map(([k, v]) => `${k}: ${v}`).join(" · ")} (per million tokens)</p>}</details></td><td>{call.model}<p className="small muted">{[call.agent, call.workflow, call.step, call.source].filter(Boolean).join(" · ") || call.role}</p>{call.run_id && <Link className="small" to={`/admin/runs/${encodeURIComponent(call.run_id)}`}>Open execution</Link>}</td><td className="small">{count(call.input_tokens)} in · {count(call.output_tokens)} out<br /><span className="muted">{count(call.cached_tokens)} cached · {count(call.reasoning_tokens)} reasoning</span></td><td>{call.outcome}{call.cache_hit && <p className="small muted">App cache hit</p>}</td><td className="n">{call.cost_source === "unknown" ? "Unknown" : money(call.cost_usd)}<p className="small muted">{call.cost_source}</p></td></tr>)}</tbody></table></div>{!calls.data.items.length && <p className="empty">No visible calls match this filter.</p>}
          <div className="row between"><span className="small muted">{count(calls.data.total)} visible calls</span><div className="row gap-2"><button disabled={!offset} onClick={() => change({ offset: String(Math.max(0, offset - 25)) })}>Previous</button><span className="small">Page {Math.floor(offset / 25) + 1}</span><button disabled={offset + 25 >= calls.data.total} onClick={() => change({ offset: String(offset + 25) })}>Next</button></div></div></>}
        </Section>
      </>}
    </>}
  </div>;
}
function Metric({ label, value, detail }: { label: string; value: string; detail: React.ReactNode }) { return <div className="panel usage-metric"><span className="label">{label}</span><strong>{value}</strong><span className="small muted">{detail}</span></div>; }

function UsageSettings() {
  const { me, readOnly, asOf, configuration, toast } = useApp();
  const canEdit = !!me?.permissions?.includes("console:manage_usage") && !readOnly && !asOf && configuration?.workspace.status !== "archived";
  const resource = useApi<Settings>("/admin/usage/settings");
  const [cap, setCap] = useState(blankCap), [editing, setEditing] = useState<Budget | null>(null);
  const [busy, setBusy] = useState(false), [error, setError] = useState<string | null>(null);
  async function save(path: string, body: unknown) {
    setBusy(true); setError(null);
    try { const updated = await api.put<Settings>(`/admin/usage/${path}`, body); resource.setData(updated); toast("Usage settings saved", "ok"); setEditing(null); setCap(blankCap); }
    catch (e) { setError(friendly(e)); } finally { setBusy(false); }
  }
  const data = resource.data;
  if (!data) return <Loading error={resource.error} />;
  return <div className="stack">
    {!canEdit && <p className="panel">Settings are read-only for this session. Return to a live, writable admin session to edit.</p>}
    {error && <p className="error" role="alert">{error}</p>}
    <Section title="Budget alerts"><form key={`${data.alerts_enabled}:${data.alert_percent}`} className="usage-controls" onSubmit={(e) => { e.preventDefault(); const form = new FormData(e.currentTarget); save("settings", { alerts_enabled: form.get("enabled") === "on", alert_percent: Number(form.get("threshold")) }); }}>
      <label className="row gap-2"><input type="checkbox" name="enabled" defaultChecked={data.alerts_enabled} disabled={!canEdit || busy} />Enable admin inbox alerts</label>
      <label>Alert at % of budget<input name="threshold" type="number" min="1" max="100" required defaultValue={data.alert_percent} disabled={!canEdit || busy} /></label>
      <button type="submit" disabled={!canEdit || busy}>Save alerts</button>
    </form><p className="small muted">The existing watchdog checks workspace-wide budgets every five minutes while the worker runs. Alerts arrive in the admin inbox at your threshold and at 100%, once per budget period. Pending and uncertain charges count toward the threshold.</p></Section>
    <Section title="Budget limits"><p className="small muted">Budgets include all workspace owners. All applicable limits are enforced; hard limits can only be lowered. The workspace settings ceiling and deployment ceiling still apply.</p>
      <div className="table-scroll"><table><thead><tr><th>Scope</th><th>Period</th><th className="n">Committed</th><th className="n">Limit</th><th className="n">Remaining</th><th>At limit</th><th /></tr></thead><tbody>{data.budgets.map((b) => <tr key={b.id}><td>{b.scope} · {b.scope_key}{b.hard && <p className="small muted">Hard limit</p>}{b.from_workspace_settings && <p className="small muted">Workspace settings ceiling</p>}</td><td>{b.period}</td><td className="n">{money(b.spent_usd)}</td><td className="n">{money(b.cap_usd)}</td><td className="n">{money(Math.max(0, b.cap_usd - b.spent_usd))}</td><td>{b.action === "skip_llm" ? "Skip model call" : b.action === "hold" ? "Hold for next period" : `Use ${b.degrade_to}`}</td><td>{b.from_workspace_settings ? <Link to="/workspace/settings">Workspace settings</Link> : <button disabled={!canEdit || busy} onClick={() => { setEditing(b); setCap({ scope: b.scope, scope_key: b.scope_key, period: b.period, cap_usd: String(b.cap_usd), action: b.action, degrade_to: b.degrade_to ?? "" }); }}>Edit</button>}</td></tr>)}</tbody></table></div>
      {!data.budgets.length && <p>No additional workspace budgets configured.</p>}
    </Section>
    <Section title={editing ? "Edit budget" : "Add budget"}><form className="usage-controls" onSubmit={(e) => { e.preventDefault(); save("budgets", { ...cap, cap_usd: Number(cap.cap_usd), degrade_to: cap.action === "degrade" ? cap.degrade_to : null }); }}>
      <label>Scope<SelectField aria-label="Scope" value={cap.scope} disabled={!canEdit || busy || !!editing} onValueChange={selectedValue => setCap({ ...cap, scope: selectedValue, scope_key: "*" })}>{["global", "workflow", "agent", "source"].map((v) => <SelectOption key={v}>{v}</SelectOption>)}</SelectField></label>
      <label>Scope key<input value={cap.scope_key} required maxLength={200} disabled={!canEdit || busy || cap.scope === "global" || !!editing} onChange={(e) => setCap({ ...cap, scope_key: e.target.value })} /></label>
      <label>Period<SelectField aria-label="Period" value={cap.period} disabled={!canEdit || busy || !!editing} onValueChange={selectedValue => setCap({ ...cap, period: selectedValue })}>{["day", "month", "total"].map((v) => <SelectOption key={v}>{v}</SelectOption>)}</SelectField></label>
      <label>Limit (USD)<input type="number" step="0.0001" min="0" max={editing?.hard ? editing.cap_usd : undefined} required value={cap.cap_usd} disabled={!canEdit || busy} onChange={(e) => setCap({ ...cap, cap_usd: e.target.value })} /></label>
      <label>At limit<SelectField aria-label="At limit" value={cap.action} disabled={!canEdit || busy || editing?.hard} onValueChange={selectedValue => setCap({ ...cap, action: selectedValue })}><SelectOption value="skip_llm">Skip model call</SelectOption><SelectOption value="hold">Hold for next period</SelectOption><SelectOption value="degrade">Use cheaper profile</SelectOption></SelectField></label>
      {cap.action === "degrade" && <label>Model profile<input required value={cap.degrade_to} disabled={!canEdit || busy || editing?.hard} onChange={(e) => setCap({ ...cap, degrade_to: e.target.value })} /></label>}
      <button type="submit" disabled={!canEdit || busy}>{busy ? "Saving…" : "Save budget"}</button>{editing && <button type="button" onClick={() => { setEditing(null); setCap(blankCap); }}>Cancel edit</button>}
    </form><p className="small muted">Use * for all items in a scope. A zero limit stops further paid dispatch. Budget periods use UTC.</p></Section>
  </div>;
}
