import { readableName } from "../../product";
import { ArrowRight } from "lucide-react";
import { Fragment } from "react";
import type { ExposurePathT } from "../../api";
import { ARROW, DIR_LABEL, dirOf, pct, str } from "../../format";
import { TickerChip } from "./TickerChip";

function steps(path: unknown): string[] {
  if (Array.isArray(path)) return path.map((x) => (typeof x === "string" ? x : str((x as { name?: string; id?: string })?.name ?? (x as { id?: string })?.id ?? x)));
  const s = str(path);
  if (!s) return [];
  return s.split(/\s*(?:→|->|>|→)\s*/).filter(Boolean);
}

/** Small graph for Portfolio: subjects (left) → mechanisms (middle) → ticker (right), from a list of paths. */
export function ExposureGraph({ paths, ticker }: { paths: (ExposurePathT | string)[]; ticker?: string }) {
  const edges: [string, string, string][] = [];
  for (const p of paths) {
    const rec: ExposurePathT = typeof p === "string" ? { path: p } : p;
    const s = steps(rec.path);
    const t = rec.ticker ?? ticker ?? s[s.length - 1] ?? "?";
    const body = s[s.length - 1] === t ? s.slice(0, -1) : s;
    const lab = body[0] ?? "?";
    const mech = body.slice(1).join(" → ") || "direct";
    edges.push([lab, mech, t]);
  }
  if (!edges.length) return <div className="small muted">No exposure paths mapped.</div>;
  return (
    <figure className="exposure-graph" style={{ margin: 0 }}>
      <div className="exposure-edges" role="img" aria-label={`Exposure graph: ${edges.map((e) => e.join(" → ")).join("; ")}`}>
        {edges.map(([lab, mechanism, target], index) => <div className="exposure-edge" key={index}>
          <span className="graph-node" title={lab}>{readableName(lab)}</span><ArrowRight size={12} aria-hidden="true" />
          <span className="graph-node" title={mechanism}>{mechanism}</span><ArrowRight size={12} aria-hidden="true" />
          <span className="graph-node ticker-node" title={target}>{target}</span>
        </div>)}
      </div>
      <figcaption className="small muted">Subject → relationship → instrument</figcaption>
    </figure>
  );
}

/** lab → mechanism → ticker as inline steps. Accepts a path string, a list, or an exposure record. */
export function ExposurePath({ p }: { p?: ExposurePathT | string | string[] | null }) {
  if (!p) return null;
  const rec: ExposurePathT = typeof p === "string" || Array.isArray(p) ? { path: p } : p;
  const parts = steps(rec.path);
  const d = dirOf(rec.direction);
  const last = parts[parts.length - 1];
  const showTicker = rec.ticker && last !== rec.ticker;
  return (
    <div className="path" aria-label="Exposure path">
      {parts.map((s, i) => (
        <Fragment key={i}>
          {i > 0 && <span className="arrow" aria-hidden>→</span>}
          {i === parts.length - 1 && !showTicker && rec.ticker
            ? <TickerChip instrumentId={rec.instrument_id} fundId={rec.fund_id} snapshotId={rec.snapshot_id} holdingStatus={rec.holding_status} ticker={rec.ticker} direction={rec.direction} held={rec.held} weight={rec.fund_weight} />
            : <span className="step">{s.includes(":") ? readableName(s) : s}</span>}
        </Fragment>
      ))}
      {showTicker && <>{parts.length > 0 && <span className="arrow" aria-hidden>→</span>}<TickerChip instrumentId={rec.instrument_id} fundId={rec.fund_id} snapshotId={rec.snapshot_id} holdingStatus={rec.holding_status} ticker={rec.ticker} direction={rec.direction} held={rec.held} weight={rec.fund_weight} /></>}
      {rec.direction != null && <span className="small muted">{ARROW[d]} {DIR_LABEL[d]}</span>}
      {rec.holding_status === "not_reconciled" && <span className="badge">Holdings not reconciled</span>}
      {rec.holding_status === "not_disclosed" && <span className="badge">Holding not disclosed</span>}
      {rec.held != null && <span className={`badge ${rec.held ? "ok" : ""}`}>{rec.held ? `held${rec.fund_weight != null ? ` ${pct(rec.fund_weight, 1)}` : ""}` : "not held"}</span>}
      {rec.note && <span className="small muted">— {rec.note}</span>}
    </div>
  );
}
