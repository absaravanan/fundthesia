import { appBase, appPath, appRoute } from "./appPath";
import { productViewName } from "./product";
/** Workspace context is URL-owned. Switching uses a new document, clearing chats,
 * evidence drawers, replay state, pending requests and streams together. */
export interface WorkspaceSummary {
  id: string; slug: string; name: string; description?: string; status: "active" | "archived";
  role?: string; read_only?: boolean; revision?: number; runtime_ready: boolean;
}
export interface ResearchPanels { metrics?: string[]; sections?: string[] }
export interface WorkspaceSettings {
  schema_version: 1;
  investment?: { enabled_valuation_templates: ("equity_multiple/v1" | "equity_fcff_dcf/v1")[]; monitor_limits?: { max_active_shared: number | null; max_active_private_per_member: number | null; minimum_interval_minutes: number | null } | null } | null;
  runtime?: { default_pack: string; default_agent: string; monitor_preset?: string | null; portfolio_fund?: string | null; periodic_tasks?: string[] };
  audiences: { id: string; name: string; description: string; presentation?: "generic" | "investment" | "technical"; model_comparisons?: boolean; insight_types?: string[]; lanes?: Record<string, string[]>; digest_sections?: Partial<Record<"en" | "de", string[]>>; minimum_tier?: "critical" | "high" | "medium" | "low" }[];
  default_audience: string;
  entity_types: { id: string; name: string; plural: string; node_kind?: string | null; fields: Record<string, unknown>; research?: ResearchPanels }[];
  views: { capability: string; label: string; enabled: boolean }[];
  landing_capability: string;
  publication: { verification: "required"; review_required: boolean; scheduled_publication: boolean };
  operations: { monthly_budget_usd: number | null; retention_days: number | null; source_update_tags?: string[] };
  agent_planning?: { required_planning: boolean; plan_nudge_limit: number | null; goal_max_turns: number | null; goal_budget_usd: number | null };
}
export interface WorkspaceConfiguration {
  available_views?: { capability: string; label: string; path: string }[];
  catalog_hash?: string;
  workspace: WorkspaceSummary; revision: number; settings: WorkspaceSettings;
  navigation: { capability: string; label: string; path: string }[];
  me: { workspace_id: string; user_id: string; role: string; audiences: string[]; read_only: boolean; permissions: string[] };
  permissions: { manage_settings: boolean; publish_insights: boolean };
  runtime_options?: { agents: { id: string; pack: string; agent_id: string; name: string }[]; presets?: { id: string; pack: string; preset_id: string; name: string }[]; funds?: { id: string; name: string }[] };
}

export function audienceInfo(configuration: WorkspaceConfiguration | null | undefined, id: string) {
  const found = configuration?.settings.audiences.find((audience) => audience.id === id);
  return { id, name: found?.name ?? (id.replaceAll("_", " ").replace(/^./, (value) => value.toUpperCase()) || "General"),
    presentation: found?.presentation ?? "generic", model_comparisons: found?.model_comparisons ?? false, insight_types: found?.insight_types ?? [], lanes: found?.lanes ?? {} };
}
export function viewLabel(configuration: WorkspaceConfiguration | null | undefined, capability: string, fallback: string) {
  return productViewName(capability, fallback);
}

export function researchPanels(configuration: WorkspaceConfiguration | null | undefined, kind: string) {
  return configuration?.settings.entity_types?.find(type => type.id === kind)?.research ?? { metrics: [], sections: [] };
}

export function entityHref(configuration: WorkspaceConfiguration | null | undefined, entity: { id: string; kind?: string; ticker?: string }) {
  return !configuration || configuration.navigation?.some(view => view.capability === "entities")
    ? `/intel/entities/${encodeURIComponent(entity.id)}` : null;
}

export function routeWorkspace(pathname = window.location.pathname): string | null {
  pathname = appRoute(pathname);
  const match = /^\/w\/([a-zA-Z0-9_-]+)(?:\/|$)/.exec(pathname);
  if (pathname.startsWith("/w/") && !match) throw new Error("Invalid workspace address");
  return match?.[1] ?? null;
}
export function workspaceBase(pathname = window.location.pathname): string {
  const id = routeWorkspace(pathname);
  return id ? appPath(`/w/${encodeURIComponent(id)}`) : appBase();
}
export function workspaceHref(id: string, path = "/intel"): string {
  return appPath(`/w/${encodeURIComponent(id)}${path.startsWith("/") ? path : "/" + path}`);
}
export function apiUrl(path: string, pathname = window.location.pathname): string {
  if (!/^\/(?!\/)/.test(path)) throw new Error("API paths must be relative to this application");
  const id = routeWorkspace(pathname);
  return `${appBase()}/api${id && !/^\/(auth|workspaces)(?:\/|$)/.test(path) ? `/workspaces/${encodeURIComponent(id)}` : ""}${path}`;
}
