import { Link, useLocation } from "react-router";
import { useApp } from "../context";

export const CONSOLE_AREAS = [
  { root: "connectors", label: "Sources & integrations", pages: [
    { path: "/admin/connectors", label: "Source connections", permission: "console:view_connectors" },
    { path: "/admin/fetched", label: "Fetched data", permission: "console:view_connectors" },
    { path: "/admin/mcp", label: "MCP servers", permission: "console:view_tools" },
  ] },
  { root: "agents", label: "Research configuration", pages: [
    { path: "/admin/agents", label: "Agents", permission: "console:view_agents" },
    { path: "/admin/agent-settings", label: "Model settings", permission: "console:view_agents" },
    { path: "/admin/prompts", label: "Instructions", permission: "console:view_knowledge" },
    { path: "/admin/skills", label: "Skills", permission: "console:view_knowledge" },
    { path: "/admin/workflows", label: "Workflows", permission: "console:view_knowledge" },
    { path: "/admin/rules", label: "Research rules", permission: "console:view_knowledge" },
    { path: "/admin/insight-types", label: "Finding types", permission: "console:view_knowledge" },
    { path: "/admin/tools", label: "Tools", permission: "console:view_tools" },
    { path: "/admin/quick-prompts", label: "Suggested questions", permission: "console:view_knowledge" },
  ] },
  { root: "documents", label: "Knowledge library", pages: [
    { path: "/admin/documents", label: "Documents", permission: "console:view_knowledge" },
    { path: "/admin/wiki", label: "Notes", permission: "console:view_knowledge" },
    { path: "/admin/files", label: "Files", permission: "console:view_knowledge" },
    { path: "/admin/memory", label: "Research lessons", permission: "console:view_knowledge" },
  ] },
  { root: "evals", label: "Quality & evaluation", pages: [
    { path: "/admin/evals", label: "Evaluations & rules", permission: "console:view_evals" },
    { path: "/admin/experiments", label: "Experiments", permission: "console:view_evals" },
    { path: "/admin/filtered", label: "Excluded items", permission: "console:view_evals" },
    { path: "/admin/inbox", label: "Response feedback", permission: "console:manage_feedback" },
  ] },
  { root: "runs", label: "Activity", pages: [
    { path: "/admin/runs", label: "Workflow runs", permission: "console:access" },
    { path: "/admin/tasks", label: "Research tasks", permission: "console:access" },
    { path: "/admin/requests", label: "Research conversations", permission: "console:view_requests" },
  ] },
];
function canonical(path: string) { return path.replace("/admin/library/", "/admin/"); }
export function consoleArea(path: string) {
  return CONSOLE_AREAS.find((area) => area.pages.some((page) => canonical(path) === page.path || canonical(path).startsWith(page.path + "/")));
}
export function ConsoleSections() {
  const { pathname } = useLocation();
  const { me } = useApp();
  const area = consoleArea(pathname);
  if (!area) return null;
  return <div className="console-area"><div className="eyebrow">{area.label}</div><nav className="section-tabs" aria-label={`${area.label} sections`}>
    {area.pages.filter((page) => me?.permissions?.includes(page.permission)).map((page) => <Link key={page.path} to={page.path}
      aria-current={canonical(pathname) === page.path || canonical(pathname).startsWith(page.path + "/") ? "page" : undefined}>{page.label}</Link>)}
  </nav></div>;
}
