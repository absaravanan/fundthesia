import { InvestmentModelSettings } from "../../components/admin/InvestmentModelSettings";
import { FundBenchmarkSettings, PerformanceSources } from "../../components/admin/PerformanceConfiguration";
import { FundMandateSettings } from "../../components/admin/FundMandateSettings";
import { McpServers } from "../../components/admin/McpServers";
import { PortfolioImports } from "../../components/admin/PortfolioImports";
import { FundRelevanceSettings } from "../../components/admin/FundRelevanceSettings";
import { ConversationManager } from "../../components/chat/ConversationManager";
import { ResourceManager } from "../../components/ResourceManager";
import { ConfigurationEditor } from "../../components/admin/ConfigurationEditor";
import { readableName } from "../../product";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { RefreshCw } from "lucide-react";
import { dt, toDate } from "../../format";
import { api, friendly } from "../../api";
import { AdminPaginationControls } from "../../components/admin/AdminPaginationControls";
import { Button } from "../../components/ui/button";
import { Empty, Loading, PageHead } from "../../components/ui";
import { useApp } from "../../context";
import { useApi } from "../../hooks";

type Row = Record<string, unknown>;
const PAGES: Record<string, { title: string; sub: string; path: string; columns: [string, string][]; kind?: string; permission: string }> = {
  requests: { title: "Research conversations", sub: "Conversations and the research they produced.", path: "/admin/requests", columns: [["title", "Conversation"], ["user", "User"], ["agent", "Agent"], ["updated_at", "Updated"]], permission: "console:view_requests" },
  inbox: { title: "Response feedback", sub: "Review feedback on analyst responses.", path: "/admin/inbox", columns: [["response", "Response"], ["feedback", "Feedback"], ["created_at", "Received"]], permission: "console:manage_feedback" },
  agents: { title: "Agents", sub: "Configure what each agent does, its model, tools and spending limit.", path: "/admin/agents", kind: "agent", columns: [["id", "Agent"], ["trust_tier", "Permission level"], ["model_role", "Model profile"], ["budget_usd", "Budget (USD)"]], permission: "console:view_agents" },
  "agent-settings": { title: "Model settings", sub: "Versioned model profiles. Save changes as drafts for evaluation.", path: "/admin/config?kind=model_profile", kind: "model_profile", columns: [["key", "Profile"], ["pack", "Configuration group"], ["version", "Version"], ["status", "Status"]], permission: "console:view_agents" },
  tools: { title: "Tools", sub: "Available agent tools, costs and access rules.", path: "/admin/tools", columns: [["display_name", "Tool"], ["family", "Family"], ["read_only", "Read only"], ["cost", "Cost"]], permission: "console:view_tools" },
  connectors: { title: "Sources & integrations", sub: "Configure source connections, encrypted credentials and collection settings. Manage remote tool servers on the MCP servers tab.", path: "/admin/connectors", columns: [["name", "Connection"], ["type", "Type"], ["category", "Category"], ["active", "Enabled"]], permission: "console:view_connectors" },
  experiments: { title: "Experiments", sub: "Recorded hypotheses, comparisons and promotion decisions.", path: "/admin/experiments", columns: [["hypothesis", "Hypothesis"], ["metric", "Metric"], ["decision", "Decision"], ["created_at", "Created"]], permission: "console:view_evals" },
  prompts: { title: "Instructions", sub: "Versioned instructions used to collect, analyze and write research.", path: "/admin/config?kind=prompt", kind: "prompt", columns: [["key", "Template"], ["pack", "Configuration group"], ["version", "Version"], ["status", "Status"]], permission: "console:view_knowledge" },
  skills: { title: "Skills", sub: "Reusable agent instructions and required tools.", path: "/admin/config?kind=skill", kind: "skill", columns: [["key", "Skill"], ["pack", "Configuration group"], ["version", "Version"], ["status", "Status"]], permission: "console:view_knowledge" },
};
function text(value: unknown): string {
  if (value == null) return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export default function Collection() {
  const { page = "requests" } = useParams();
  const { tokenValue } = useApp();
  const extra: Record<string, [string, string]> = { workflows: ["workflows", "Workflows"], rules: ["rules", "Research rules"], "insight-types": ["insight-types", "Finding types"] };
  if (page === "mcp") return <><PageHead title="MCP servers" sub="Manage remote tool servers, authentication and agent discovery." /><McpServers /></>;
  if (extra[page]) return <><PageHead title={extra[page][1]} sub="Create and revise versioned research configuration. Review and activate drafts before they affect research." /><ResourceManager resource={extra[page][0]} label={extra[page][1].toLowerCase()} />{page === "rules" && <><InvestmentModelSettings /><FundRelevanceSettings /><FundMandateSettings /><FundBenchmarkSettings /></>}</>;
  return <CollectionPage key={`${page}:${tokenValue}`} page={page} />;
}

function CollectionPage({ page }: { page: string }) {
  const info = PAGES[page];
  const { me, toast, configuration } = useApp();
  const allowed = Boolean(info && me?.permissions?.includes(info.permission));
  const { data, error, reload } = useApi<Row[]>(allowed ? info.path : null);
  const detailPanel = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const [current, setCurrent] = useState(1);
  const [selected, setSelected] = useState<Row | null>(null);
  useEffect(() => { if (selected) detailPanel.current?.scrollIntoView?.({ block: "start" }); }, [selected]);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [savedDraft, setSavedDraft] = useState<string | null>(null);
  const [requestMessages, setRequestMessages] = useState<Row[]>([]);
  const detailVersion = useRef(0);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [messageError, setMessageError] = useState<string | null>(null);
  useEffect(() => () => { detailVersion.current++; }, []);
  function close() { detailVersion.current++; setSelected(null); setRequestMessages([]); setLoadingMessages(false); setMessageError(null); }
  async function view(row: Row) {
    const version = ++detailVersion.current;
    setSelected(row); setDraft(JSON.stringify(row.body ?? row, null, 2)); setRequestMessages([]); setMessageError(null);
    setLoadingMessages(page === "requests");
    if (page !== "requests") return;
    try {
      const messages = await api.get<Row[]>(`/admin/requests/${row.id}`);
      if (version === detailVersion.current) setRequestMessages(messages);
    } catch (e) { if (version === detailVersion.current) setMessageError(friendly(e)); }
    finally { if (version === detailVersion.current) setLoadingMessages(false); }
  }
  const filtered = useMemo(() => (data ?? []).filter((r) => JSON.stringify(r).toLowerCase().includes(query.toLowerCase())), [data, query]);
  const canEdit = Boolean(me?.permissions?.includes(info?.kind === "agent" || info?.kind === "model_profile" ? "console:manage_agents" : "console:manage_knowledge"));
  if (!info) return <Empty>Page not found.</Empty>;
  if (!me) return <Loading />;
  if (!allowed) return <Empty>Your account does not have access to {info.title.toLowerCase()}.</Empty>;
  const totalPages = Math.max(1, Math.ceil(filtered.length / 25));
  const activePage = Math.min(current, totalPages);
  async function save() {
    if (!selected) return;
    setSaving(true);
    try {
      const saved = await api.post<{ id: string }>("/admin/config", { pack: selected.pack, key: selected.key, kind: info.kind, body: JSON.parse(draft) });
      toast("Draft saved. Run checks and review it before activation.", "ok"); setSavedDraft(saved.id); reload(); setSelected(null);
    } catch (e) { toast(friendly(e), "error"); }
    finally { setSaving(false); }
  }
  return <>
    <PageHead title={info.title} sub={info.sub} right={<div className="row"><Button variant="outline" onClick={reload}><RefreshCw size={14} />Refresh</Button></div>} />
    {page === "connectors" && me?.permissions?.includes("console:view_knowledge") && <p className="small muted">Source connections collect material. Manage retained documents and files in <Link to="/admin/documents">Knowledge library →</Link></p>}
    {({ agents: "agents", "agent-settings": "model-settings", prompts: "instructions", skills: "skills", connectors: "connectors", experiments: "experiments" } as Record<string, string>)[page] && <ResourceManager resource={({ agents: "agents", "agent-settings": "model-settings", prompts: "instructions", skills: "skills", connectors: "connectors", experiments: "experiments" } as Record<string, string>)[page]} label={page === "connectors" ? "source connection" : info.title.toLowerCase()} initialOpen={page === "connectors"} />}
    {page === "requests" && <ConversationManager />}
    {page === "connectors" && <><PortfolioImports /><PerformanceSources /></>}
    {savedDraft && <div className="panel stack" role="status"><p>Configuration draft saved. The active research behavior has not changed.</p>{configuration?.permissions.manage_settings ? <Link to={`/workspace/settings?configuration=${encodeURIComponent(savedDraft)}#research-configuration`}>Run checks and activate this draft →</Link> : <p className="small muted">A workspace administrator can review and activate this draft in Workspace settings.</p>}</div>}
    <div className="filters"><input aria-label={`Search ${info.title}`} placeholder="Search…" value={query} onChange={(e) => { setQuery(e.target.value); setCurrent(1); }} /><span className="small muted">{filtered.length} records</span></div>
    {!data ? <Loading error={error} /> : !filtered.length ? <Empty>No {info.title.toLowerCase()} found.</Empty> : <div className="panel table-wrap collection-table">
      <table><thead><tr>{info.columns.map(([key, label]) => <th key={key}>{label}</th>)}<th><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{filtered.slice((activePage - 1) * 25, activePage * 25).map((row, index) => <tr key={text(row.id ?? index)}>
          {info.columns.map(([key]) => <td key={key} className="max-w-md">{key.endsWith("_at") && toDate(row[key]) ? <time dateTime={String(row[key])} title={String(row[key])} className="small muted whitespace-nowrap">{dt(row[key])}</time> : <span className="line-clamp-3">{["id", "key", "family", "trust_tier", "model_role"].includes(key) ? readableName(text(row[key])) : text(row[key])}</span>}</td>)}
          <td><Button variant="ghost" disabled={saving} onClick={() => view(row)}>View</Button></td>
        </tr>)}</tbody></table>
      <AdminPaginationControls page={activePage} totalPages={totalPages} totalCount={filtered.length} pageSize={25} onPageChange={setCurrent} />
    </div>}
    {page === "tools" && <><p className="permission-notice">Built-in tools are supplied by the backend. Configure allowed tools on Agents; add external connections in Sources & integrations. Execution records remain read-only.</p><Link to="/admin/agents">Manage agent tools →</Link><McpServers compact /></>}
    {selected && <div ref={detailPanel} className="panel stack">
      <div className="row between"><h2 className="font-semibold">{text(selected.title ?? selected.name ?? selected.key ?? selected.id)}</h2><Button variant="ghost" disabled={saving} onClick={close}>Close</Button></div>
      {page === "requests" && (loadingMessages || messageError) && <Loading error={messageError} />}
      {page === "requests" && !loadingMessages && !messageError && !requestMessages.length && <Empty>No messages in this conversation.</Empty>}
      {page === "requests" && requestMessages.map((m) => <div className="source-update" key={text(m.id)}><div className="label">{text(m.role)}</div><p className="whitespace-pre-wrap">{text(m.content)}</p><RunPlanSummary result={m.result as Row | undefined} />{Boolean((m.result as Row)?.run_id) && <Link to={`/admin/runs/${(m.result as Row).run_id}`}>View run trace</Link>}</div>)}
      {Boolean(selected.href) && <Link to={String(selected.href)}>Open conversation</Link>}
      {info.kind ? <><ConfigurationEditor kind={info.kind} value={draft} onChange={setDraft} readOnly={!canEdit || saving} />
        {canEdit && <Button className="self-start" disabled={saving} onClick={save}>Save draft</Button>}</> : <dl className="grid gap-3">{Object.entries(selected).filter(([key]) => key !== "schema").map(([key, value]) => <div key={key}><dt className="small muted">{key.replaceAll("_", " ")}</dt><dd className="whitespace-pre-wrap break-words">{text(value)}</dd></div>)}</dl>}
      {page === "connectors" && me.permissions?.includes("console:manage_connectors") && <Button className="self-start" variant="outline" onClick={async () => { try { await api.patch(`/admin/connectors/${selected.id}`, { active: !selected.active }); setSelected(null); reload(); } catch (e) { toast(friendly(e), "error"); } }}>{selected.active ? "Disable connection" : "Enable connection"}</Button>}
    </div>}
  </>;
}

/** Plan, hook and goal outcome of one agent turn (from the stored run result). */
function RunPlanSummary({ result }: { result?: Row }) {
  if (!result) return null;
  const plan = (result.plan as { id: string; step: string; status: string; note?: string }[] | null) ?? [];
  const goal = result.goal as { objective: string; status: string; criteria_met: number; criteria_total: number; turns_used: number; max_turns: number; stop_reason?: string } | null;
  const hooks = (result.plan_hooks as { hooks: string[]; round: number }[] | null) ?? [];
  if (!plan.length && !goal && !hooks.length) return null;
  return <details className="small"><summary>Plan {text(result.plan_status ?? "none")}{hooks.length ? ` · ${hooks.length} harness check${hooks.length > 1 ? "s" : ""}` : ""}{goal ? ` · goal ${goal.status}` : ""}{result.automatic === "goal" ? " · automatic goal turn" : ""}</summary>
    {plan.length > 0 && <ol>{plan.map(s => <li key={s.id}>{s.step} · {s.status}{s.note ? ` — ${s.note}` : ""}</li>)}</ol>}
    {hooks.map((h, i) => <p key={i} className="muted">Sent back by {h.hooks.join(", ")} at model call {h.round}</p>)}
    {goal && <p className="muted">Goal: {goal.objective} — {goal.status}, {goal.criteria_met}/{goal.criteria_total} criteria, turn {goal.turns_used}/{goal.max_turns}{goal.stop_reason ? `, ${goal.stop_reason}` : ""}</p>}
  </details>;
}
