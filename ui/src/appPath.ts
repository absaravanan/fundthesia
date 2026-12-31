/** URL mount point, supplied by Vite at build time. */
export function appBase(): string { return import.meta.env.BASE_URL.replace(/\/$/, ""); }
export function appPath(path: string): string {
  const base = appBase();
  return base && (path === base || path.startsWith(base + "/")) ? path : base + path;
}
export function appRoute(path = window.location.pathname): string {
  const base = appBase();
  return base && (path === base || path.startsWith(base + "/")) ? path.slice(base.length) || "/" : path;
}
