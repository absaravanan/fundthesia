import { ConsoleLink } from "../ConsoleLink";
import { researchDestination } from "../../navigation";
import { Link, useLocation } from "react-router";

/** Accept saved Ather `href` and hash routes as well as current notification URLs. */
export function NotificationLinks({ links, watchId }: { links: unknown; watchId?: string | null }) {
  const location = useLocation();
  if (!Array.isArray(links)) return null;
  return <>{links.map((link, index) => {
    if (!link || typeof link !== "object") return null;
    const raw = link.url ?? link.href;
    if (typeof raw !== "string") return null;
    let url = raw.startsWith("#/") ? raw.slice(1) : raw;
    if (/[\\\s\u0000-\u001f]/.test(url)) return null;
    if (watchId && /^\/intel\/watch(?:\?|$)/.test(url)) {
      const linked = new URL(url, "http://localhost");
      linked.searchParams.set("status", "all"); linked.searchParams.set("watch_id", watchId);
      url = linked.pathname + linked.search;
    }
    if (url.startsWith("/") && !location.pathname.startsWith("/admin")) url = researchDestination(url);
    const label = typeof link.label === "string" && link.label ? link.label : url;
    if (url.startsWith("/admin/") && !location.pathname.startsWith("/admin")) return <ConsoleLink key={index} to={url}>{label}</ConsoleLink>;
    if (url.startsWith("/") && !url.startsWith("//")) return <Link key={index} to={url}>{label}</Link>;
    if (/^https?:\/\//i.test(url)) return <a key={index} href={url} target="_blank" rel="noopener noreferrer">{label}</a>;
    return null;
  })}</>;
}
