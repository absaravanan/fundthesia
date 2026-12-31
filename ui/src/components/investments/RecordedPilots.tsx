import { useState } from "react";
import { Link } from "react-router";
import { dt } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { Empty, Loading, Section, TableRegion } from "../ui";
import "./recorded-pilots.css";

export interface PilotRate {
  successes: number; failures: number; unclear: number; total: number; rate: number | null;
  resolved_rate?: number | null; resolved_denominator?: number; full_cohort_bounds?: [number, number];
  not_applicable?: number; cohort_total?: number;
}
interface Ranking { precision_at_10: PilotRate; random_eligible_usefulness: PilotRate; action_sensible_top10: PilotRate;
  action_sensible_random: PilotRate; lift: { difference_percentage_points: number | null; ratio: number | null; reason?: string | null } }
interface PilotSummary { id: string; title: string; evaluator_type: string; status: string; recorded_at: string; unique_review_items: number; cohort_counts: Record<string, number>; fingerprint: string }
interface PilotDetail extends PilotSummary {
  results: { metrics: { extraction: Record<string, PilotRate>; ranking: Record<string, Ranking>; missed_useful: Record<string, { useful_to_either_audience: PilotRate }> }; limitations: string[] };
  provenance: { method?: string; model?: string; completed_at?: string; limitations?: string[]; human_labels_untouched?: boolean };
  holdout: { n: number; counts: Record<string, { fully_supported: number; qualifiers_preserved: number; useful_core_preserved: number; abstentions: number; count: number }>;
    paired_preferences: Record<string, number>; candidate_A_counts?: Record<string, number>; limitations: string[]; method?: string };
  protocol: string; report: string; limitations: string[]; integrity: { verified: boolean; artifact_hashes: Record<string, string> };
}
interface ReviewItem { review_id: string; kind: string; claim?: string; finding_id?: string; memberships: string[]; label: Record<string, string>;
  proposed_action?: Record<string, unknown>; source_passages: { source_id: string; text: string }[];
  sources: { source_id: string; title: string; url?: string; full_text: string; published_at?: string; fetched_at?: string; full_text_sha256?: string }[] }
const labels: Record<string, string> = { investment: "Investment", ai_team: "AI team", accepted_random30: "Random accepted findings", terminal_intake20: "Excluded / background sources", unresolved10: "Unresolved sources", investment_top10: "Investment · top ranked", investment_random10: "Investment · random", ai_team_top10: "AI team · top ranked", ai_team_random10: "AI team · random", attribution: "Attribution", details_correct: "Dates and numbers", novelty: "Novelty", fully_supported: "Fully supported claims" };
const name = (s: string) => labels[s] ?? s.replaceAll("_", " ");
const percent = (n: number) => `${Number((n * 100).toFixed(1))}%`;

export function PilotRateDisplay({ value }: { value: PilotRate }) {
  return <div className="pilot-rate"><strong>{value.successes}/{value.total}</strong> <span>{value.rate === null ? "Rate unresolved" : percent(value.rate)}</span>
    <small>{value.unclear ? `${value.unclear} unclear` : "No unclear ratings"}{value.not_applicable ? ` · ${value.not_applicable} not applicable` : ""}</small>
    {value.unclear > 0 && value.full_cohort_bounds && <small>Possible range: {percent(value.full_cohort_bounds[0])}–{percent(value.full_cohort_bounds[1])}</small>}
  </div>;
}

function ReadError({ error, reload }: { error: string; reload: () => void }) {
  return <div className="panel"><p role="alert">{error}</p><button onClick={reload}>Try again</button></div>;
}
const safeUrl = (url?: string) => { try { const u = new URL(url ?? ""); return ["http:", "https:"].includes(u.protocol) ? u.href : null; } catch { return null; } };

function SampleBrowser({ id }: { id: string }) {
  const resource = useApi<ReviewItem[]>(`/system/quality/pilots/${encodeURIComponent(id)}/items`);
  const [cohort, setCohort] = useState("");
  const [query, setQuery] = useState("");
  if (resource.error) return <ReadError error={resource.error} reload={resource.reload} />;
  if (!resource.data) return <Loading label="Loading retained evidence and AI labels…" />;
  const items = resource.data;
  const cohorts = [...new Set(items.flatMap(item => item.memberships))];
  const visible = items.filter(item => (!cohort || item.memberships.includes(cohort)) && `${item.review_id} ${item.claim ?? ""} ${item.label.notes ?? ""} ${item.sources.map(s => s.title).join(" ")}`.toLowerCase().includes(query.toLowerCase()));
  return <div className="pilot-samples">
    <p className="small muted">These labels are locked AI judgments. Sample membership is now visible; this is an audit view, not a blinded human review form.</p>
    <div className="pilot-controls"><label>Sample group<select value={cohort} onChange={e => setCohort(e.target.value)}><option value="">All sample groups</option>{cohorts.map(c => <option key={c} value={c}>{name(c)}</option>)}</select></label><label>Find a reviewed item<input type="search" value={query} placeholder="Review ID, claim or review note" onChange={e => setQuery(e.target.value)} /></label></div>
    <p className="small muted">{visible.length} of {items.length} unique items. Filtering does not change the recorded metrics.</p>
    {!visible.length && <Empty>No reviewed items match these filters.</Empty>}
    {visible.map(item => <details className="pilot-sample" key={item.review_id}>
      <summary><span className="mono small">{item.review_id}</span><span>{item.claim || item.sources[0]?.title || "Source-only item"}</span><span className="badge">{item.label.supported || "Source review"}</span></summary>
      <div className="pilot-sample-body">
        <div className="row">{item.memberships.map(c => <span className="badge" key={c}>{name(c)}</span>)}{item.finding_id && <Link to={`/intel/insights/${encodeURIComponent(item.finding_id)}`}>Open finding →</Link>}</div>
        <p className="pilot-note">{item.label.notes || "No review note recorded."}</p>
        <dl className="pilot-labels">{Object.entries(item.label).filter(([k, v]) => v && !["notes", "review_id", "evaluator_id", "evaluator_type"].includes(k)).map(([k, v]) => <div key={k}><dt>{name(k)}</dt><dd>{v}</dd></div>)}</dl>
        {item.proposed_action && <details><summary>Actions assessed by the reviewer</summary><pre className="pilot-source">{JSON.stringify(item.proposed_action, null, 2)}</pre></details>}
        {item.sources.map(source => <details key={source.source_id}><summary>Source · {source.title || source.source_id}</summary>
          <p className="small muted">Published {source.published_at ? dt(source.published_at) : "unknown"} · Captured {source.fetched_at ? dt(source.fetched_at) : "unknown"}</p>
          {safeUrl(source.url) && <a href={safeUrl(source.url)!} target="_blank" rel="noopener noreferrer">Open original source ↗</a>}
          {item.source_passages.filter(p => p.source_id === source.source_id).map((passage, i) => <blockquote key={i}>{passage.text}</blockquote>)}
          <h4>Full retained source text</h4><pre className="pilot-source">{source.full_text || "No source body was retained. Missing text does not establish irrelevance."}</pre>
          {source.full_text_sha256 && <p className="small mono pilot-hash">SHA-256 {source.full_text_sha256}</p>}
        </details>)}
      </div>
    </details>)}
  </div>;
}

function PilotResults({ pilot }: { pilot: PilotDetail }) {
  const [showSamples, setShowSamples] = useState(false);
  const m = pilot.results.metrics;
  const primary = m.extraction.fully_supported;
  const missed = m.missed_useful;
  const limitations = [...new Set([...(pilot.limitations ?? []), ...(pilot.results.limitations ?? []), ...(pilot.provenance.limitations ?? [])])];
  return <div className="recorded-pilot">
    <section className="panel pilot-intro">
      <div className="row"><span className="badge warn">AI-only pilot</span><span className="badge">Human validation pending</span><span className="small muted">Recorded {dt(pilot.recorded_at)}</span></div>
      <h2>{pilot.title}</h2><p>How well does the research funnel preserve evidence and surface useful developments?</p>
      <p className="small muted">{pilot.unique_review_items} unique reviewed items · Frozen retrospective research · Useful means a score of at least 2 on a 0–3 rubric.</p>
      <p className="pilot-caution">These are AI judgments, not human ground truth, overall recall or evidence of investment returns.</p>
    </section>
    <div className="pilot-stat-grid">
      {primary && <div className="panel"><span className="small muted">Fully supported · random accepted</span><PilotRateDisplay value={primary} /></div>}
      {Object.entries(m.ranking).map(([audience, rank]) => <div className="panel" key={audience}><span className="small muted">{name(audience)} · useful top ranked</span><PilotRateDisplay value={rank.precision_at_10} /></div>)}
      {missed.unresolved10 && <div className="panel"><span className="small muted">Useful material · unresolved sample</span><PilotRateDisplay value={missed.unresolved10.useful_to_either_audience} /></div>}
    </div>
    <Section title="Does ranking surface more useful research?">
      <TableRegion label="Ranking usefulness comparison"><table><thead><tr><th>Audience</th><th>Top ranked · useful</th><th>Random eligible · useful</th><th>Difference</th><th>Sensible top-ranked actions</th></tr></thead><tbody>{Object.entries(m.ranking).map(([audience, rank]) => <tr key={audience}><th scope="row">{name(audience)}</th><td><PilotRateDisplay value={rank.precision_at_10} /></td><td><PilotRateDisplay value={rank.random_eligible_usefulness} /></td><td>{rank.lift.difference_percentage_points === null ? "Unresolved" : `${rank.lift.difference_percentage_points > 0 ? "+" : ""}${Number(rank.lift.difference_percentage_points.toFixed(1))} pp`}<div className="small muted">{rank.lift.ratio === null ? "Ratio unavailable" : `${Number(rank.lift.ratio.toFixed(2))}× ratio`}</div></td><td><PilotRateDisplay value={rank.action_sensible_top10} /></td></tr>)}</tbody></table></TableRegion>
      <p className="small muted">Top ranked within the frozen eligible historical cohort, not the global live feed. Differences are descriptive; a sensible action alone does not establish a useful signal.</p>
    </Section>
    <div className="pilot-two-col">
      <Section title="Can the claims be trusted?"><TableRegion label="Claim evidence assessment"><table><thead><tr><th>Dimension</th><th>Supported / sampled</th></tr></thead><tbody>{Object.entries(m.extraction).map(([key, metric]) => <tr key={key}><th scope="row">{name(key)}</th><td><PilotRateDisplay value={metric} /></td></tr>)}</tbody></table></TableRegion><p className="small muted">Partly supported claims do not count as fully supported. Unknown novelty is not evidence of a new development.</p></Section>
      <Section title="What useful material was missed?"><TableRegion label="Excluded and unresolved useful sources"><table><thead><tr><th>Source group</th><th>Useful to either audience</th></tr></thead><tbody>{Object.entries(missed).map(([key, metric]) => <tr key={key}><th scope="row">{name(key)}</th><td><PilotRateDisplay value={metric.useful_to_either_audience} /></td></tr>)}</tbody></table></TableRegion><p className="small muted">Unresolved work is separate from rejected or background material. Possible ranges reflect unclear labels, not statistical confidence intervals. These samples do not establish overall recall.</p></Section>
    </div>
    <Section title="Inspect the judgments and evidence" right={<button onClick={() => setShowSamples(v => !v)} aria-expanded={showSamples}>{showSamples ? "Hide sample review" : "Review sample"}</button>}>
      <p>Open the frozen claims, AI review notes, proposed actions and retained source text behind the results.</p>
      {showSamples && <SampleBrowser id={pilot.id} />}
    </Section>
    <p className="small muted">The prompt comparison is recorded under <Link to="/admin/evals?tab=trials">Experiments →</Link>.</p>
    <Section title="Method and limitations">
      {pilot.provenance.method && <p>{pilot.provenance.method}</p>}{pilot.provenance.model && <p className="small muted">{pilot.provenance.model}</p>}
      <ul className="pilot-limits">{limitations.map((limit, i) => <li key={i}>{limit}</li>)}</ul>
      <div className="row"><span className="badge">{pilot.integrity.verified ? "Imported artifact hashes verified" : "Artifact verification unavailable"}</span><span className="small muted">Integrity checks establish reproducibility, not judgment correctness.</span></div>
      <details><summary>Frozen rubric and complete report</summary><h4>Rubric</h4><pre className="pilot-source">{pilot.protocol}</pre><h4>Report</h4><pre className="pilot-source">{pilot.report}</pre></details>
      <details><summary>Artifact fingerprints</summary><p className="small mono pilot-hash">Run {pilot.fingerprint}</p><pre className="pilot-source">{JSON.stringify(pilot.integrity.artifact_hashes, null, 2)}</pre></details>
    </Section>
  </div>;
}

function PilotExperiment({ pilot }: { pilot: PilotDetail }) {
  if (!pilot.holdout) return <Empty><h2>Not evaluated</h2><p>No frozen prompt comparison is recorded for this study.</p></Empty>;
  return <div className="recorded-pilot"><section className="panel pilot-intro"><div className="row"><span className="badge warn">AI-only offline experiment</span><span className="badge">Evaluated · not promoted</span></div><h2>Preserving essential claim qualifications</h2><p>Hypothesis: retaining necessary scope and conditions in the factual claim improves support compared with moving them into limitations.</p><p className="small muted">{pilot.holdout.n} fresh findings · Version 2 versus version 3 · One generation per arm</p></section>
    {pilot.holdout && <Section title="Focused improvement · fresh offline check">
      <p>The revised repair prompt retains essential qualifications inside the factual claim. This is an isolated prompt check, not a replay of the production pipeline.</p>
      <TableRegion label="Fresh holdout prompt comparison"><table><thead><tr><th>Prompt</th><th>Fully supported</th><th>Qualifications preserved</th><th>Useful core preserved</th><th>Abstentions</th></tr></thead><tbody>{Object.entries(pilot.holdout.counts).map(([arm, row]) => <tr key={arm}><th scope="row">{arm === "before" ? "Before" : arm === "after" ? "Revised" : name(arm)}</th><td>{row.fully_supported}/{row.count}</td><td>{row.qualifiers_preserved}/{row.count}</td><td>{row.useful_core_preserved}/{row.count}</td><td>{row.abstentions}/{row.count}</td></tr>)}</tbody></table></TableRegion>
      <p className="small">Paired preferences: {Object.entries(pilot.holdout.paired_preferences).map(([arm, count]) => `${arm === "after" ? "revised" : arm} ${count}`).join(" · ")}.</p>
      <ul className="pilot-limits">{pilot.holdout.limitations.map((limit, i) => <li key={i}>{limit}</li>)}</ul>
    </Section>}
    <p className="small muted">This comparison does not establish production gains. <Link to="/admin/evals?tab=research">View the underlying research evaluation →</Link></p>
  </div>;
}

export function RecordedPilots({ view = "research" }: { view?: "research" | "experiments" }) {
  const list = useApi<PilotSummary[]>("/system/quality/pilots");
  const [requested, setRequested] = useQueryParam("pilot", "");
  const selected = requested || list.data?.[0]?.id || "";
  const detail = useApi<PilotDetail>(selected ? `/system/quality/pilots/${encodeURIComponent(selected)}` : null);
  if (list.error) return <ReadError error={list.error} reload={list.reload} />;
  if (!list.data) return <Loading label="Loading recorded pilots…" />;
  if (!list.data.length) return <Empty><h2>{view === "experiments" ? "No recorded offline comparison" : "AI evaluation not recorded"}</h2><p>{view === "experiments" ? "A comparison needs a declared hypothesis, frozen inputs, outputs for each variant and separate review judgments." : "No imported AI study is visible in this workspace. Human studies are listed separately below; an absent AI study does not imply a quality score."}</p></Empty>;
  return <div className="recorded-pilot"><div className="pilot-picker"><label>Recorded evaluation<select value={selected} onChange={e => setRequested(e.target.value)}>{list.data.map(p => <option key={p.id} value={p.id}>{p.title} · {dt(p.recorded_at)}</option>)}</select></label></div>
    {detail.error ? <ReadError error={detail.error} reload={detail.reload} /> : detail.data ? (view === "experiments" ? <PilotExperiment key={detail.data.id} pilot={detail.data} /> : <PilotResults key={detail.data.id} pilot={detail.data} />) : <Loading label="Loading pilot results…" />}
  </div>;
}
