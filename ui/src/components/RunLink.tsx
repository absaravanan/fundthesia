import type { ReactNode } from "react";
import { Link, useLocation } from "react-router";

export function RunLink({ id, children = "View run trace" }: { id: string; children?: ReactNode }) {
  const location = useLocation();
  const prefix = location.pathname.startsWith("/intel") ? "/intel" : "/admin";
  return <Link to={`${prefix}/runs/${encodeURIComponent(id)}`} state={{ from: location.pathname + location.search + location.hash, fromState: location.state }}>{children}</Link>;
}
