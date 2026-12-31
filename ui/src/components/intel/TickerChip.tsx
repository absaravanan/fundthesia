import { Link } from "react-router";
import { ARROW, DIR_LABEL, dirOf, pct } from "../../format";

export function TickerChip({ ticker, instrumentId, fundId, snapshotId, holdingStatus, direction, held, weight, move, link = true }: {
  ticker?: string; direction?: string | null; held?: boolean; weight?: number | null; move?: number | null; link?: boolean;
  instrumentId?: string; fundId?: string | null; snapshotId?: string | null; holdingStatus?: string;
}) {
  if (!ticker) return null;
  const d = dirOf(direction);
  const status = holdingStatus === "not_disclosed" ? "holding not disclosed" : holdingStatus === "not_reconciled" ? "holdings not reconciled" : held === true ? "held" : held === false ? "not held" : "holding status unknown";
  const query = new URLSearchParams();
  if (fundId) query.set('fund', fundId);
  if (snapshotId) query.set('portfolio_snapshot', snapshotId);
  const title = [`${ticker}: ${DIR_LABEL[d]}`, status, weight != null ? `weight ${pct(weight, 1)}` : "",
    move != null ? `day move ${pct(move, 1)}` : ""].filter(Boolean).join(" · ");
  const body = (
    <>
      {held && <span className="dot" aria-label="held" />}
      {ticker} {direction != null && <span aria-hidden>{ARROW[d]}</span>}
      <span className="sr-only">{[direction != null ? DIR_LABEL[d] : "", held ? "held" : ""].filter(Boolean).map((part) => `, ${part}`).join("")}</span>
    </>
  );
  return link
    ? <Link to={`/intel/book/${encodeURIComponent(instrumentId ?? ticker)}${query.size ? `?${query}` : ''}`} className={`chip ${d}`} title={title}>{body}</Link>
    : <span className={`chip ${d}`} title={title}>{body}</span>;
}
