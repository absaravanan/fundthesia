import { Link } from "react-router";
import { useApp } from "../../context";
import { dt, num, pct } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { Loading } from "../ui";

interface EvaluationContext { scope: string; can_open_console: boolean; items: {
  protocol_id: string; title: string; visibility: string; mode: string; split: string; source: string; forecast_channel: string;
  horizon_days: number; sample_inputs: boolean; outcome_cutoff: string; status: string; market_input_warning: string | null;
  matched_captures: { id: string; ticker: string; direction: string; p: number | null; frozen_at: string }[];
  metrics: { eligible_forecasts: number; resolved_forecasts: number; unknown_outcomes: number; resolved_story_clusters: number;
    brier: number | null; reference_brier: number | null; observed_event_rate: number | null; interval_eligible: boolean; interval_reason: string;
    intervals: Record<string, { lower: number | null; upper: number | null; reason: string }> } | null;
  qualifications: string[];
}[] }

export function ForecastContext({ findingId }: { findingId: string }) {
  const [fund] = useQueryParam("fund");
  const { asOf } = useApp();
  const read = useApi<EvaluationContext>(fund ? `/intel/investments/forecast-evaluation-context?${new URLSearchParams({ finding_id: findingId, fund_id: fund })}` : null);
  if (!fund) return <p className="small muted">Select a fund in its relevance panel to review evaluation context for this forecast.</p>;
  if (!read.data) return <Loading error={read.error} />;
  return <details className="stack"><summary>Evaluation evidence for this finding</summary><p className="small muted">{read.data.scope}</p>
    {!read.data.items.length && <p className="small muted">No visible frozen evaluation includes this finding for the selected fund at this cutoff.</p>}
    {read.data.items.map(row => <article key={row.protocol_id} className="card stack small"><h4>{row.title}</h4>
      <div className="row">{row.sample_inputs && <span className="badge warn">Sample evaluation</span>}<span>{row.mode} · {row.split.replaceAll("_", " ")} · {row.visibility}</span></div>
      <p>{row.source} · {row.forecast_channel} channel · {row.horizon_days} trading observations. Outcome cutoff {dt(row.outcome_cutoff)}.</p>
      <p>The probability event is call correctness under the frozen market-model return definition.</p>
      {row.matched_captures.map(capture => <p key={capture.id}>Frozen capture: {capture.ticker} · {capture.direction} · Model estimate {capture.p === null ? "unavailable" : pct(capture.p)} · {dt(capture.frozen_at)}.</p>)}
      {row.metrics ? <><p>{row.metrics.resolved_forecasts} observable outcomes from {row.metrics.eligible_forecasts} eligible forecasts · {row.metrics.resolved_story_clusters} resolved stories · {row.metrics.unknown_outcomes} unknown outcomes excluded.</p>
        <p>Equal-story Brier loss: {row.metrics.brier === null ? "unavailable" : num(row.metrics.brier, 4)}; registered reference loss: {row.metrics.reference_brier === null ? "unavailable" : num(row.metrics.reference_brier, 4)}. Observed call-correctness base rate: {row.metrics.observed_event_rate === null ? "unavailable" : pct(row.metrics.observed_event_rate)}.</p>
        <p>{row.metrics.interval_reason} Counts and these results do not establish calibration or investment alpha.</p></> : <p>Outcomes have not been finalized. No accuracy result is asserted.</p>}
      {row.metrics && <details><summary>95% story-cluster intervals</summary><p>Intervals resample whole stories; cross-story market dependence is not modeled.</p>{Object.entries(row.metrics.intervals ?? {}).map(([measure, interval]) => <p key={measure}>{measure.replaceAll("_", " ")}: {interval.lower === null || interval.upper === null ? `unavailable · ${interval.reason}` : `${num(interval.lower, 4)} to ${num(interval.upper, 4)}`}</p>)}</details>}
      {row.market_input_warning && <p className="banner small">{row.market_input_warning}</p>}
      {!!row.qualifications.length && <details><summary>Uncertainty and evaluation limits</summary>{row.qualifications.map(value => <p key={value}>{value}</p>)}</details>}
      {read.data!.can_open_console && <Link to={`/admin/evals?${new URLSearchParams({ tab: "score", forecast_protocol: row.protocol_id, ...(asOf ? { as_of: asOf } : {}) })}`}>Open this evaluation in Quality &amp; evaluation →</Link>}
    </article>)}
  </details>;
}
