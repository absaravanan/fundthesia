import type { WorkspaceConfiguration } from "./workspace";

export function isResearchLocation(path: string): boolean {
  return /^\/(?:intel(?:[/?#]|$)|workspace\/settings(?:[?#]|$))/.test(path) && !/[\\\u0000-\u001f]/.test(path);
}

export function researchLanding(configuration?: WorkspaceConfiguration | null): string {
  if (!configuration) return "/intel";
  const views = configuration.navigation.filter((view) => isResearchLocation(view.path));
  return views.find((view) => view.capability === configuration.settings.landing_capability)?.path ?? views[0]?.path ?? "/workspace/settings";
}

/** Saved notifications may still contain the old system or console addresses. */
export function researchDestination(path: string): string {
  const canonical = path.replace(/^\/intel\/(?:labs|people)(?=\/|[?#]|$)/, "/intel/entities")
    .replace(/^\/intel\/system(?=\/|$)/, "/system");
  const research = canonical.replace(/^\/(?:admin|system)\/(tasks|runs|filtered)(?=\/|[?#]|$)/, "/intel/$1");
  return research.replace(/^\/system(?=\/|$)/, "/admin").replace(/^\/admin\/quality(?=\/|[?#]|$)/, "/admin/evals");
}

export function researchSection(path: string): string {
  path = researchDestination(path);
  if (/^\/intel\/entities(?:\/|$)/.test(path)) return "/intel/entities";
  if (/^\/intel\/(?:insights?|filtered)(?:\/|$)/.test(path)) return "/intel";
  if (/^\/intel\/runs(?:\/|$)/.test(path)) return "/intel/tasks";
  return path;
}
