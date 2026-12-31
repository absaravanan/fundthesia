import type { Audience } from "./api";

/** Explicit live mode prevents a recipient's saved replay date from changing a shared view. */
export function sharedView(search: string): { asOf?: string | null; audience?: Audience } {
  const params = new URLSearchParams(search);
  const at = params.get("as_of");
  const lens = params.get("lens");
  const date = at && at !== "live" ? new Date(at) : null;
  return {
    ...(at === "live" ? { asOf: null } : date && !Number.isNaN(date.getTime()) ? { asOf: date.toISOString() } : {}),
    ...(lens !== null && /^[a-z][a-z0-9_-]{0,63}$/.test(lens) ? { audience: lens } : {}),
  };
}

export function shareUrl(href: string, asOf: string | null, audience: Audience): string {
  const url = new URL(href);
  url.searchParams.delete("ev");
  url.searchParams.set("as_of", asOf ?? "live");
  url.searchParams.set("lens", audience);
  return url.toString();
}

export function signInDestination(value: unknown): string {
  return typeof value === "string" && /^\/(?!\/)/.test(value) && !/[\\\x00-\x1f]/.test(value) && !/^\/(?:login|auth\/callback)(?:[/?#]|$)/i.test(value)
    ? value : "/intel";
}
