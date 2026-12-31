import { Link } from "react-router";
import { dt, num } from "../../format";

/** The calm sentinel: nothing material since …, with counts and a link to Filtered. */
export function NothingMaterial({ nm, tail = false, coverageIncomplete = false }: { nm: { reviewed?: number; filtered?: number; since?: string } | null | undefined; tail?: boolean; coverageIncomplete?: boolean }) {
  if (!nm) return null;
  return (
    <div className="panel sentinel" role="status" data-testid="nothing-material">
      <div>{coverageIncomplete ? "Coverage is incomplete. No additional material findings in the reviewed items" : tail ? "No additional material findings in reviewed items" : "No material findings in reviewed items"} since {dt(nm.since)}.</div>
      <div className="small">
        {num(nm.reviewed ?? 0)} items reviewed, {num(nm.filtered ?? 0)} excluded ·{" "}
        <Link to="/intel/filtered">Review excluded items →</Link>
      </div>
    </div>
  );
}
