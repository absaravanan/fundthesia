import type { ComponentProps } from "react";
import { ArrowUpRight } from "lucide-react";
import { Link } from "react-router";

/** Mark deliberate exits from research into the administrative console. */
export function ConsoleLink({ children, ...props }: ComponentProps<typeof Link>) {
  return <Link {...props} className={`console-link ${props.className ?? ""}`} title={props.title ?? "Open in admin console"}>{children}{" "}<span className="console-link-label">Console</span><ArrowUpRight size={12} aria-hidden="true" /></Link>;
}
