import { Link } from "react-router";
import { ARROW, DIR_LABEL, dirOf, shortId } from "../../format";

export function PillarChip({ thesis, pillar, impact, why }: { thesis?: string; pillar?: string; impact?: string; why?: string }) {
  if (!thesis && !pillar) return null;
  const d = dirOf(impact);
  const tid = shortId(thesis);
  const label = `${tid}${pillar ? ` ${shortId(pillar)}` : ""}`;
  return (
    <Link to={`/intel/theses/${encodeURIComponent(tid)}`} className={`chip ${d}`} title={`${label}: ${DIR_LABEL[d]}${why ? ` — ${why}` : ""}`}>
      {label} <span aria-hidden>{ARROW[d]}</span><span className="sr-only">{DIR_LABEL[d]}</span>
    </Link>
  );
}
