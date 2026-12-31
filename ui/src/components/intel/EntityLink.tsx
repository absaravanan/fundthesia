import { readableName } from "../../product";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { useApp } from "../../context";
import { entityHref } from "../../workspace";

export function EntityLink({ id, kind, children }: { id: string; kind?: string; children?: ReactNode }) {
  const { configuration } = useApp();
  const href = entityHref(configuration, { id, kind });
  return href ? <Link to={href}>{children ?? readableName(id)}</Link> : <span>{children ?? readableName(id)}</span>;
}
