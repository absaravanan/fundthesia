import { EntityLink } from "./EntityLink";
import { CitedText } from "./CitationChip";
import { isSample } from "../../product";
import { forwardRef } from "react";
import { Link, useLocation } from "react-router";
import type { Card } from "../../api";
import { useApp } from "../../context";
import { audienceInfo } from "../../workspace";
import { ago, ARROW, arr, dirOf, num, obj, str } from "../../format";
import { Copy } from "../ui";
import { FeedbackBar } from "./FeedbackBar";
import { PillarChip } from "./PillarChip";
import { TickerChip } from "./TickerChip";
import { InsightBadge, TierBadge } from "./TierBadge";
import { RelevanceExcerpt } from "../investments/FundRelevancePanel";

export type CardVariant = "pm" | "ai" | "compact" | "generic";

function WhyLine({ c }: { c: Card }) {
  const bits: string[] = [];
  if (c.why?.row) bits.push(`row ${c.why.row}`);
  if (c.why?.rationale) bits.push(`“${c.why.rationale}”`);
  if (c.sources != null) bits.push(`${c.sources} source${Number(c.sources) === 1 ? "" : "s"}`);
  if (c.lead_days != null) bits.push(`lead ${+Number(c.lead_days).toFixed(1)}d`);
  const route = obj(c.why?.route);
  if (route.decision) bits.push(`route ${str(route.decision)}${route.rule ? ` (${str(route.rule)})` : ""}`);
  if (!bits.length) return null;
  return <div className="why" data-testid="why-line">Processing details: {bits.join(" · ")}</div>;
}

function benchmarks(v: unknown): string {
  if (!v) return "";
  if (typeof v === "string") return v;
  if (Array.isArray(v)) return v.map((x) => (typeof x === "string" ? x : Object.entries(obj(x)).map(([k, y]) => `${k} ${str(y)}`).join(" "))).join(" · ");
  return Object.entries(obj(v)).map(([k, y]) => `${k} ${str(y)}`).join(" · ");
}

/** Snippet / model id / repo with a copy button. */
export function HowToTry({ value }: { value: unknown }) {
  if (!value) return null;
  const s = typeof value === "string" ? value : str(obj(value).snippet ?? obj(value).model_id ?? obj(value).repo ?? value);
  if (/^https?:\/\//.test(s) && !s.includes("\n")) {
    return <div className="small">how to try: <a href={s} target="_blank" rel="noreferrer">{s}</a> <Copy text={s} /></div>;
  }
  return <div><span className="label">how to try</span><div className="snippet mono">{s}<Copy text={s} /></div></div>;
}

export const InsightCard = forwardRef<HTMLDivElement, {
  card: Card; variant?: CardVariant; audience?: string; selected?: boolean; actions?: boolean; onFocus?: () => void;
}>(function InsightCard({ card: c, variant: requestedVariant, audience, selected, actions = true, onFocus }, ref) {
  const { configuration, audience: activeAudience } = useApp();
  const aud = audience ?? activeAudience;
  const presentation = audienceInfo(configuration, aud).presentation;
  const variant = requestedVariant ?? (presentation === "investment" ? "pm" : presentation === "technical" ? "ai" : "generic");
  const location = useLocation();
  const take = obj(c.take);
  const tier = String(c.tier ?? "low");
  const verdict = (c.verdict || str(take.adopt).toUpperCase() || "") as string;
  const status = String(c.status ?? "");
  const step = str(take.suggested_step ?? take.step ?? take.action ?? take.next_step);
  const debate = c.debate && !c.debate.shadow ? c.debate : null;
  const f = c.forecast;
  const summary = str(take.summary ?? take.what_it_means ?? take.impact);
  const uncertainty = status === "caveated" || arr<string>(c.badges).includes("CAVEATED");
  const findingHref = `/intel/insight/${encodeURIComponent(c.id)}${c.fund_relevance ? `?fund=${encodeURIComponent(c.fund_relevance.fund_id)}` : ""}`;
  return (
    <article ref={ref} tabIndex={-1} onFocus={onFocus}
      className={`card tier-${c.fund_relevance?.review_priority ?? tier} st-${status} ${variant === "compact" ? "compact" : ""} ${selected ? "selected" : ""} ${status === "abstained" ? "abstained" : ""}`}
      data-testid="insight-card" data-variant={variant} aria-label={`${c.fund_relevance ? `Fund review ${c.fund_relevance.review_priority}` : `${tier} insight`}: ${c.claim ?? ""}`}>
      <div className="row between">
        <div className="row" style={{ gap: 6 }}>
          {!c.fund_relevance && <TierBadge tier={tier} />}
          {c.priority_origin === "legacy" && <span className="badge" title="Retained scoring from the earlier pipeline; not a new model-owned assessment.">Legacy scoring</span>}
          {isSample(c) && <span className="badge warn">Sample data</span>}
          {c.type && <span className="label insight-type">{c.type.replace(/_/g, " ")}</span>}
          {arr<string>(c.badges).map((b) => <InsightBadge key={b} b={b} />)}
          {variant === "ai" && verdict && <span className={`verdict ${verdict}`} data-testid="verdict">{verdict}</span>}
        </div>
        <span className="small muted num">{ago(c.available_at)}{c.revision && c.revision > 1 ? ` · rev ${c.revision}` : ""}</span>
      </div>
      <Link to={findingHref} state={{ from: location.pathname + location.search }} className="claim">{c.claim ?? "(no claim)"}</Link>
      {c.fund_relevance && <RelevanceExcerpt result={c.fund_relevance} findingId={c.id} />}
      {summary && summary !== c.claim && <p className="finding-summary small"><span className="label">Why it matters</span> <CitedText text={summary} /></p>}
      {arr<string>(c.entities).length > 0 && <div className="row small" aria-label="Related records"><span className="label">Related records</span>{arr<string>(c.entities).slice(0, 5).map(identifier => <EntityLink key={identifier} id={identifier} />)}</div>}
      <div className="finding-evidence"><span>Evidence: {status ? status.replaceAll("_", " ") : "Not recorded"}</span>
        <Link to={`/intel/insight/${encodeURIComponent(c.id)}#evidence`}>{c.sources != null ? `${c.sources} source${Number(c.sources) === 1 ? "" : "s"} · View evidence` : "View evidence"}</Link>
        {uncertainty && <span>Some claims remain unverified</span>}
        {status === "abstained" && <span>Evidence insufficient</span>}
      </div>
      {status === "abstained" && <div className="small">Extraction abstained: the sources did not contain enough to state this safely.</div>}
      {variant !== "compact" && (
        <>
          {step && <p className="small"><span className="label">Suggested next step</span> <CitedText text={step} /></p>}
          <details className="finding-details"><summary>Analysis details</summary>
          {c.fund_relevance && <p className="small muted">General research priority: {tier}. Fund review priority uses the selected holdings snapshot and a separate assessment.</p>}
          {variant === "pm" && (
            <>
              {(arr(c.exposure).length > 0 || arr(c.theses).length > 0) && (
                <div className="chips">
                  {arr<NonNullable<Card["exposure"]>[number]>(c.exposure).map((x, i) => (
                    <TickerChip key={`${x.ticker}-${i}`} ticker={x.ticker} direction={x.direction} held={x.held} weight={x.fund_weight} />
                  ))}
                  {arr<NonNullable<Card["theses"]>[number]>(c.theses).map((t, i) => <PillarChip key={i} {...t} />)}
                </div>
              )}
              {f && f.ticker && <div className="small">forecast: {ARROW[dirOf(f.direction)]} {f.ticker}{f.horizon_days ? ` ${f.horizon_days}d` : ""} <span className="badge warn">Predictive accuracy not yet established</span></div>}

            </>
          )}
          {variant === "ai" && (
            <div className="stack" style={{ gap: 4 }}>
              <div className="row small" style={{ gap: 12 }}>
                {take.effort != null && <span><span className="label">effort</span> {str(take.effort)}</span>}
                {(take.licence ?? take.license) != null && <span><span className="label">licence</span> {str(take.licence ?? take.license)}</span>}
                {take.cost != null && <span><span className="label">cost</span> {str(take.cost)}</span>}
              </div>
              {take.benchmarks != null && <div className="small"><span className="label">benchmarks</span> {benchmarks(take.benchmarks)}</div>}
              {take.how_to_try != null && <HowToTry value={take.how_to_try} />}
            </div>
          )}
          {variant === "generic" && <div className="stack gap-2">{["questions", "risks"].map((key) => take[key] && take[key] !== c.claim ? <p className="small" key={key}>{str(take[key])}</p> : null)}</div>}
          {debate && <div className="small"><span className="badge b-contested">⇅ bull vs bear</span> lean <b>{debate.lean === "bull" ? "▲ bull" : debate.lean === "bear" ? "▼ bear" : str(debate.lean ?? "neutral")}</b></div>}
          <WhyLine c={c} />
          </details>
          {actions && <div style={{ marginTop: 8 }}><FeedbackBar insightId={c.id} audience={aud} fundId={c.fund_relevance?.fund_id} snapshotId={c.fund_relevance?.snapshot_id} type={c.type} entities={arr<string>(c.entities)} claim={c.claim} compact /></div>}
        </>
      )}
      {variant === "compact" && <details className="finding-details"><summary>Processing details</summary><WhyLine c={c} /></details>}
    </article>
  );
});
