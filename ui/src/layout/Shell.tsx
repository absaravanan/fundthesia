import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { Bot, Brain, FlaskConical, CalendarClock, Database, Folder, Gauge, ListFilter, ListTodo, PlayCircle, Plug, ScrollText, SlidersHorizontal, Sparkles, Users, Wrench, Zap, Activity, ChartNoAxesCombined, BookOpen, ChevronDown, ChevronRight, FileText, House, Menu, MessageSquare, PanelLeftClose, PanelLeftOpen, Plus, Search, Settings, ShieldCheck, Telescope, X, type LucideIcon } from "lucide-react";
import { useApi, useInterval, useModalFocus } from "../hooks";
import { isResearchLocation, researchLanding, researchSection } from "../navigation";
import { RESEARCH_NAVIGATION } from "../product";
import { CONSOLE_AREAS, consoleArea } from "./ConsoleSections";
import { api } from "../api";
import { WorkspaceSwitcher } from "./WorkspaceSwitcher";
import { ConversationManager } from "../components/chat/ConversationManager";
import type { ChatSummary } from "../components/chat/ChatScreen";
import { Button } from "../components/ui/button";
import { useApp } from "../context";
import { readPreference, writePreference } from "../preferences";
import { AccountMenu, ReplayBar, TopBar } from "./WorkspaceControls";

export const ADMIN_GROUPS = [
  { name: "Workspace administration", pages: [["ops", "System health"], ["usage", "Usage & costs"], ["connectors", "Sources & integrations"], ["schedules", "Automations"], ["runs", "Activity"]] },
  { name: "Research management", pages: [["agents", "Research configuration"], ["documents", "Knowledge library"], ["register", "Coverage management"], ["evals", "Quality & evaluation"]] },
  { name: "Workspace", pages: [["users", "Members & access"]] },
];

const ADMIN_ICONS: Record<string, LucideIcon> = {
  usage: ChartNoAxesCombined, requests: MessageSquare, inbox: MessageSquare, agents: Bot, "agent-settings": SlidersHorizontal,
  schedules: CalendarClock, connectors: Plug, experiments: FlaskConical, evals: ShieldCheck,
  tools: Wrench, users: Users, prompts: ScrollText, skills: Sparkles, "quick-prompts": Zap,
  memory: Brain, documents: FileText, wiki: BookOpen, files: Folder, runs: PlayCircle,
  register: Database, filtered: ListFilter, ops: Gauge, tasks: ListTodo,
};

export function Shell({ children }: { children: ReactNode }) {
  const location = useLocation();
  const admin = location.pathname.startsWith("/admin");
  const { me, tokenValue, isOperator, configuration, workspaceChange, asOf } = useApp();
  const [collapsed, setCollapsed] = useState(() => readPreference("sidebar") === "collapsed");
  const [mobile, setMobile] = useState(false);
  const [recents, setRecents] = useState<ChatSummary[]>([]);
  const [recentOpen, setRecentOpen] = useState(false);
  const chatEnabled = !configuration || configuration.navigation.some((view) => view.capability === "chat");
  const chatRoute = location.pathname.startsWith("/intel/ask");
  const compact = collapsed && !mobile;
  const sidebar = useRef<HTMLElement>(null);
  useModalFocus(sidebar, mobile, () => setMobile(false));
  useEffect(() => { setRecentOpen(chatRoute); }, [chatRoute]);
  useEffect(() => { setMobile(false); }, [location.pathname]);
  useEffect(() => {
    const desktop = window.matchMedia?.("(min-width: 901px)");
    if (!desktop) return;
    const dismiss = () => { if (desktop.matches) setMobile(false); };
    desktop.addEventListener("change", dismiss);
    dismiss();
    return () => desktop.removeEventListener("change", dismiss);
  }, []);
  useEffect(() => {
    let live = true;
    setRecents([]);
    if (!chatEnabled) return;
    const reload = () => api.get<ChatSummary[]>("/conversations").then((r) => { if (live) setRecents(r); }).catch(() => { if (live) setRecents([]); });
    reload(); window.addEventListener("fi:conversations", reload);
    return () => { live = false; window.removeEventListener("fi:conversations", reload); };
  }, [tokenValue, configuration?.workspace.id, chatEnabled]);
  const iconFor: Record<string, LucideIcon> = { feed: House, entities: Search, reports: FileText, watch: Activity, chat: MessageSquare, portfolio: BookOpen, benchmarking: Telescope, theses: FileText };
  const researchNav = RESEARCH_NAVIGATION.filter(item => !item.capability || (configuration ? configuration.navigation.some(view => view.capability === item.capability) : ["feed", "chat", "entities", "watch", "reports"].includes(item.capability)));
  const navSummary = useApi<{ active_tasks: number; review_drafts: number; review_drafts_more: boolean }>(asOf || admin ? null : "/intel/navigation-summary");
  useInterval(navSummary.reload, asOf || admin ? null : 30_000);
  const badge = (path: string) => path === "/intel/tasks" ? navSummary.data?.active_tasks : path === "/intel/drafts" ? navSummary.data?.review_drafts : 0;
  const returnKey = `research_return_${configuration?.workspace.id ?? me?.workspace_id ?? "default"}`;
  const savedReturn = readPreference(returnKey, "", "session");
  const returnToResearch = isResearchLocation(savedReturn) ? savedReturn : researchLanding(configuration);
  useEffect(() => {
    const current = location.pathname + location.search + location.hash;
    if (!admin && isResearchLocation(current)) writePreference(returnKey, current, "session");
  }, [admin, location.pathname, location.search, location.hash, returnKey]);
  const visibleAdminGroups = ADMIN_GROUPS.map((group) => ({ ...group, pages: group.pages.filter(([page]) => {
    const area = CONSOLE_AREAS.find((item) => item.root === page);
    if (area) return area.pages.some((item) => me?.permissions?.includes(item.permission));
    const permission: Record<string, string> = { usage: "console:view_usage", users: "console:manage_users", connectors: "console:view_connectors", schedules: "console:view_schedules", ops: "console:access", register: "console:access" };
    return Boolean(me?.permissions?.includes(permission[page] ?? "console:access"));
  }) })).filter((group) => group.pages.length > 0);
  const consoleAccess = Boolean(me?.permissions?.includes("console:access"));
  return <div className={`shell ${collapsed ? "collapsed" : ""} ${mobile ? "mobile-open" : ""}`}>
    <button className="sidebar-scrim" aria-label="Close navigation" onClick={() => setMobile(false)} />
    <aside ref={sidebar} onClick={(event) => { if ((event.target as Element).closest("a[href]")) setMobile(false); }} className="shell-sidebar" aria-label={admin ? "Admin navigation" : "Workspace navigation"}>
      <div className="row between shell-brand-row">
        {!compact && <Link to="/intel" className="shell-brand"><span className="brand-mark"><ChartNoAxesCombined size={19} strokeWidth={2} /></span><span>Fundthesia<small>{admin ? "Administration" : "Research intelligence"}</small></span></Link>}
        <Button className="desktop-collapse" size="icon" variant="ghost" aria-label={compact ? "Expand sidebar" : "Collapse sidebar"} onClick={() => { setCollapsed(!collapsed); writePreference("sidebar", !collapsed ? "collapsed" : "expanded"); }}>{compact ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}</Button>
        <Button className="mobile-menu" variant="ghost" size="icon" aria-label="Close navigation" onClick={() => setMobile(false)}><X size={16} /></Button>
      </div>
      {!compact && <WorkspaceSwitcher />}
      {admin ? <Link className="shell-link" to={returnToResearch} aria-label="Back to research"><House size={16} />{!compact && "Back to research"}</Link> : <div className="stack shell-tools">
        {chatEnabled && (configuration?.workspace.status === "archived" || workspaceChange ? <Button variant="outline" disabled className="justify-start">New research chat</Button> : <Button variant="outline" asChild className="justify-start"><Link to="/intel/ask" aria-label="New research chat" onClick={() => window.dispatchEvent(new Event("fi:new-chat"))}><Plus size={16} />{!compact && "New research chat"}</Link></Button>)}
        <Button variant="ghost" className="sidebar-search text-muted-foreground" title="Search workspace (⌘K)" onClick={() => { setMobile(false); window.dispatchEvent(new Event("fi:search")); }} aria-label="Search workspace"><Search size={16} /></Button>
      </div>}
      <div className="shell-navigation"><nav aria-label="Primary" className={admin ? undefined : "research-navigation"}>{admin ? visibleAdminGroups.map((g) => <div key={g.name}>
        {!compact && <div className="shell-label">{g.name}</div>}
        {g.pages.map(([p, label]) => { const Icon = ADMIN_ICONS[p] ?? Settings; return <NavLink key={p} to={CONSOLE_AREAS.find((area) => area.root === p)?.pages.find((page) => me?.permissions?.includes(page.permission))?.path ?? `/admin/${p}`} title={label} className={`shell-link ${consoleArea(location.pathname)?.root === p ? "active" : ""}`}><Icon size={16} />{!compact && label}</NavLink>; })}
      </div>) : ["Start", "Explore", "Follow up", "Outputs"].map(group => { const items = researchNav.filter(item => item.group === group); return items.length ? <div key={group}>{!compact && <div className="shell-label">{group}</div>}{items.map(({ path, label, capability }) => { const Icon = capability ? iconFor[capability] ?? FileText : path === "/intel/tasks" ? ListTodo : FileText; const count = badge(path); return <NavLink className={({ isActive }) => `shell-link ${isActive || researchSection(location.pathname) === path ? "active" : ""}`} key={path} to={path} end={path === "/intel"} title={`${label}${count ? ` (${count})` : ""}`}><Icon size={16} />{!compact && <>{label}{Boolean(count) && <span className="badge" aria-label={`${count}${path === "/intel/drafts" && navSummary.data?.review_drafts_more ? "+" : ""} ${path === "/intel/tasks" ? "active tasks" : "drafts awaiting review"}`}>{count}{path === "/intel/drafts" && navSummary.data?.review_drafts_more ? "+" : ""}</span>}</>}</NavLink>; })}</div> : null; })}</nav>
      {!admin && chatEnabled && <div className="shell-recents">
        <div className="shell-recents-header">{!compact && <button className="ghost w-full justify-between text-muted-foreground" aria-expanded={recentOpen} onClick={() => setRecentOpen(!recentOpen)}>Recent chats {recentOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button>}<ConversationManager key={configuration?.workspace.id ?? tokenValue} onOpen={() => setMobile(false)} /></div>
        {!compact && recentOpen && (recents.length ? recents.map((c) => <NavLink key={c.id} className="shell-link" title={c.title} to={`/intel/ask/${c.id}`}>{c.title}</NavLink>) : <div className="small muted px-3 py-2">Your conversations will appear here.</div>)}
      </div>}
      </div>
      <div className="shell-footer stack">
        {configuration && <NavLink className="shell-link" to="/workspace/settings" title="Workspace settings"><Settings size={16} />{!compact && "Workspace settings"}</NavLink>}
        {!admin && consoleAccess && <Link className="shell-link" to="/admin" aria-label="Admin console"><ShieldCheck size={16} />{!compact && "Admin console"}</Link>}
        <AccountMenu compact={compact} />
      </div>
    </aside>
    <section className="shell-content" inert={mobile}>
      <header className="shell-header"><Button className="mobile-menu" variant="ghost" size="icon" onClick={() => setMobile(true)} aria-label="Open navigation"><Menu size={18} /></Button>
        {admin ? <><span className="font-medium">Admin console</span><span className="muted small">{isOperator ? "Manage your workspace" : "View workspace configuration"}</span><span className="grow" /><span className="small muted">{me?.user_id}</span></> : <TopBar />}
      </header>
      {!admin && <ReplayBar />}
      {admin && !isOperator && <div className="permission-notice" role="note">Your role is {me?.role ?? "Viewer"}. You can inspect this console; editing shared configuration requires Operator or Admin access. Member access and budgets require Admin.</div>}
      <div className="shell-scroll" id="workspace-scroll">{children}</div>
    </section>
  </div>;
}
