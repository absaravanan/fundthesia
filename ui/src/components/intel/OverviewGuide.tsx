import { useState } from "react";
import { Link } from "react-router";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
import { ConsoleLink } from "../ConsoleLink";

export function OverviewGuide({ emptyReason, onClear }: { emptyReason: string; onClear: () => void }) {
  const { me, configuration, asOf } = useApp();
  const setup = ["no_sources", "sources_disabled", "collection_pending"].includes(emptyReason);
  const descriptions: Record<string, string> = {
    no_sources: "No sources are configured. An authorized administrator can connect permitted sources to establish research coverage.",
    sources_disabled: "Configured sources are disabled. An authorized administrator can review source setup; opening Research does not start collection.",
    collection_pending: "Active sources have no successful collection recorded. An authorized administrator can inspect collection status and decide the next step.",
    filters: "Available findings are excluded by this view’s filters. Adjust them or broaden the period.",
    no_relevant_findings: "No relevant findings are available in this view. Try a wider period or another research context. Missing findings do not establish that nothing happened.",
  };
  return <section className="panel stack" aria-label="Getting started"><h2>{setup ? "Research coverage needs setup" : "Find a starting point"}</h2><p>{descriptions[emptyReason] ?? descriptions.no_relevant_findings}</p><div className="row">{!setup && <button onClick={onClear}>Clear filters and view 14 days</button>}{configuration?.navigation.some(view => view.capability === "chat") && <Link className="btn" to="/intel/ask">Open Research</Link>}{setup && me?.permissions?.includes("console:access") && me.permissions.includes("console:view_connectors") && !asOf && <ConsoleLink to="/admin/connectors">Review source setup</ConsoleLink>}</div><details><summary>Your first useful investigation</summary><ol><li>Choose a relevant finding in Overview.</li><li>Read why it matters and open its cited evidence.</li><li>Choose Investigate to carry its context into a private chat.</li><li>Save selected material to Drafts or create a follow-up. Sharing remains a separate action.</li></ol></details></section>;
}
export function TrendsPreview({ entityId, fundId, snapshotId }: { entityId?: string; fundId?: string; snapshotId?: string | null }) {
  const { configuration, audience } = useApp();
  const enabled = configuration?.navigation.some(view => view.capability === "benchmarking");
  const query = new URLSearchParams({ audience });
  if (entityId) query.set("entity", entityId);
  if (fundId) query.set("fund", fundId);
  if (snapshotId && fundId) query.set("snapshot_id", snapshotId);
  const { data, error } = useApi<{ trends: { theme: string; label?: string; sample?: boolean; findings?: { id: string; claim: string }[] }[] }>(enabled ? `/intel/radar?${query}` : null);
  if (!enabled) return null;
  return <section className="panel stack" aria-label="Trends preview"><div className="row between"><h2>Relevant trends</h2><Link to="/intel/radar">Open Trends</Link></div><p className="small muted">Patterns in collected evidence for this research focus{fundId ? " and known fund-related records" : entityId ? " and selected subject" : ""}; these do not establish predictive confidence.{fundId && " Undisclosed holdings and unavailable relationships are not represented."}</p>{error ? <p role="status">Trend preview unavailable. Open Trends to retry.</p> : !data ? <p>Loading trends…</p> : !data.trends.length ? <p className="small muted">No trends meet the activity threshold in available coverage.</p> : data.trends.slice(0, 3).map(trend => <article key={trend.theme}><h3>{trend.label ?? trend.theme.replaceAll("_", " ")}{trend.sample && <span className="badge warn">Includes sample data</span>}</h3>{trend.findings?.slice(0, 1).map(finding => <Link key={finding.id} to={`/intel/insight/${encodeURIComponent(finding.id)}`}>{finding.claim}</Link>)}</article>)}</section>;
}

export function FirstInvestigationGuide() {
  const [baselineOpen, setBaselineOpen] = useState(false);
  const { data, error } = useApi<{ contextual_investigations: number; saved_finding_drafts_from_context: number; published_selected_findings: number; qualification: string }>(baselineOpen ? "/intel/journey-baseline" : null);
  return <details className="panel"><summary>Start with one useful finding</summary><ol><li>Read what changed and why it matters.</li><li>Inspect its cited source evidence and coverage limits.</li><li>Choose Investigate to continue privately with the same subject.</li><li>Save selected material to Drafts or create a follow-up. Sharing requires a separate review and publication action.</li></ol><details onToggle={event => setBaselineOpen(event.currentTarget.open)}><summary>Your workflow baseline</summary>{error ? <p role="status">Baseline unavailable.</p> : !data ? <p>Loading baseline…</p> : <><p>Contextual investigations: {data.contextual_investigations} · Saved finding drafts from those chats: {data.saved_finding_drafts_from_context} · Published selected findings: {data.published_selected_findings}</p><p className="small muted">{data.qualification}</p><p className="small muted">During a usability review, measure time to understand a finding, whether its evidence is inspected, whether the next action is predictable, who can see selected material, and whether a match is distinguished from a confirmed condition.</p></>}</details></details>;
}
