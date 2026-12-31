import { Link } from "react-router";
import { useApp } from "../../context";
import { audienceInfo, viewLabel } from "../../workspace";
import { readableName } from "../../product";
import { Empty, Loading, PageHead, Section } from "../../components/ui";
import { arr, num, obj, str } from "../../format";
import { useApi, useQueryParam } from "../../hooks";

type Trend = { theme?: string; label?: string; z?: number; weekly?: number[]; entities?: string[]; entity_names?: Record<string, string>; insight_ids?: string[]; findings?: { id: string; claim: string; sample?: boolean }[]; sample?: boolean; recent_sum?: number };
type EmergentTopic = { topic_id: string; label: string; summary?: string; is_ai_technical?: boolean; label_source?: string; z?: number; weekly?: number[]; latest_count?: number; labs?: string[]; people?: string[]; entity_names?: Record<string, string>; citations?: { item_id: string; title?: string; url?: string; available_at?: string }[] };
interface ModelPoint { id?: string; score?: number; usd_per_mtok?: number; in_stack?: boolean; on_frontier?: boolean }
interface RadarData {
  trends?: Trend[]; silence?: unknown[];
  emergent_topics?: { title?: string; note?: string; period?: string; topics?: EmergentTopic[] } | null;
  frontier?: { points?: ModelPoint[]; stack?: ModelPoint[]; beats_stack?: unknown[]; benchmark?: string; incomparable?: string[]; comparison_digest?: string } | null;
}
function Spark({ values }: { values: number[] }) {
  if (!values.length) return null;
  const max = Math.max(...values, 1);
  const d = values.map((value, i) => `${i ? "L" : "M"}${i / Math.max(values.length - 1, 1) * 120},${30 - value / max * 28}`).join(" ");
  return <svg width="120" height="32" viewBox="0 0 120 32" role="img" aria-label={`Weekly evidence activity: ${values.join(", ")}`}><path d={d} fill="none" stroke="var(--agent)" strokeWidth="1.5" /></svg>;
}
export default function Radar() {
  const { audience, configuration } = useApp();
  const technical = audienceInfo(configuration, audience).model_comparisons;
  const [tab, setTab] = useQueryParam("view", "trends");
  const comparing = technical && tab === "comparisons";
  const { data, error } = useApi<RadarData>(`/intel/radar?audience=${encodeURIComponent(audience)}`);
  const snapshot = data?.frontier;
  const comparable = arr<ModelPoint>(snapshot?.points).filter((point) => point.score != null && point.usd_per_mtok != null);
  const target = comparable.filter((point) => point.in_stack);
  return <div>
    <PageHead title={viewLabel(configuration, "benchmarking", "Trends")} sub="Patterns across recent findings, with the evidence behind each change." />
    {technical && <div className="section-tabs" role="group" aria-label="Trend views"><button aria-pressed={!comparing} onClick={() => setTab("trends")}>Emerging trends</button><button aria-pressed={comparing} onClick={() => setTab("comparisons")}>Model comparisons</button></div>}
    {!data ? <Loading error={error} /> : comparing ? <Section title="Model comparisons">
      <p className="small muted">Compare recorded model quality and price against the configured models in use. Results apply only to matching evaluation protocols.</p>
      {!target.length || comparable.length < 2 || !snapshot?.comparison_digest ? <Empty>No comparable baseline is available. Add benchmark results, prices and a comparison target before drawing a conclusion.</Empty> : <>
        <p>{arr(snapshot.beats_stack).length ? "Alternatives outperform at least one configured model on the recorded quality and price measures." : "No recorded alternative outperforms the configured models on both quality and price."}</p>
        <p className="small muted">Benchmark: {snapshot.benchmark ? readableName(snapshot.benchmark) : "Not specified"}</p>
        <div className="table-wrap"><table><thead><tr><th>Model</th><th>Comparison target</th><th>Benchmark score</th><th>USD / million tokens</th></tr></thead><tbody>{comparable.map((point) => <tr key={point.id}><td>{point.id}</td><td>{point.in_stack ? "In use" : "Alternative"}</td><td>{num(point.score, 2)}</td><td>{num(point.usd_per_mtok, 2)}</td></tr>)}</tbody></table></div>
      </>}
      {arr(snapshot?.incomparable).length > 0 && <p className="small muted">{arr(snapshot?.incomparable).length} models excluded because evaluation protocols are missing or differ.</p>}
    </Section> : <>
      <Section title="Emerging trends">
        <p className="small muted">Unusually high evidence activity across at least two tracked subjects. Activity is compared with the prior 12-week baseline; it does not measure confidence or predict an outcome.</p>
        {!arr(data.trends).length ? <Empty>No cross-subject trends meet the activity threshold in the available evidence.</Empty> : <div className="radar-trends">{arr<Trend>(data.trends).map((trend) => {
          const subjects = trend.entities ?? [];
          return <article className="tile" key={trend.theme}>
            <div className="row between"><h3>{trend.label ?? readableName(trend.theme ?? "Trend")}</h3>{trend.sample && <span className="badge warn">Includes sample data</span>}</div>
            <Spark values={trend.weekly ?? []} />
            <p className="small">Evidence activity increased across {subjects.length} tracked subjects.</p>
            <p className="small muted">{subjects.map((id) => trend.entity_names?.[id] ?? readableName(id)).join(", ")}</p>
            <details><summary>Activity calculation</summary><p className="small muted">Standardized activity change: {num(trend.z, 1)}. Recent findings are weighted for novelty; repeated coverage has less weight.</p></details>
            <div className="trend-evidence">{trend.findings?.length ? trend.findings.slice(0, 3).map((finding) => <Link key={finding.id} className="small" to={`/intel/insight/${encodeURIComponent(finding.id)}`}>{finding.claim}{finding.sample ? " · Sample data" : ""}</Link>) : (trend.insight_ids ?? []).slice(0, 3).map((id, i) => <Link key={id} className="small" to={`/intel/insight/${encodeURIComponent(id)}`}>Supporting finding {i + 1}</Link>)}</div>
          </article>;
        })}</div>}
      </Section>
      <Section title="Emergent topics">
        <p className="small muted">{data.emergent_topics?.note ?? "Topics found by grouping recent items by meaning, with no fixed theme list. Trending means trending among the labs and people we track, not across the web."}{data.emergent_topics?.period ? ` Week ${data.emergent_topics.period}.` : ""}</p>
        {!data.emergent_topics ? <Empty>No emergent-topic scan has run yet. It runs with the weekly trends job.</Empty> : !arr(data.emergent_topics.topics).length ? <Empty>No new topic grew across two or more tracked labs this week.</Empty> : <div className="radar-trends">{arr<EmergentTopic>(data.emergent_topics.topics).map((topic) => {
          const subjects = [...(topic.labs ?? []), ...(topic.people ?? [])];
          return <article className="tile" key={topic.topic_id}>
            <div className="row between"><h3>{topic.label}</h3>{topic.label_source === "title_words" && <span className="badge" title="Named from frequent title words; no model label">Automatic label</span>}</div>
            <Spark values={topic.weekly ?? []} />
            {topic.summary && <p className="small">{topic.summary}</p>}
            <p className="small muted">{num(topic.latest_count)} items this week · {subjects.map((id) => topic.entity_names?.[id] ?? readableName(id)).join(", ")}</p>
            <details><summary>Activity calculation</summary><p className="small muted">Standardized activity change: {num(topic.z, 1)} against the prior weeks.</p></details>
            <div className="trend-evidence">{(topic.citations ?? []).slice(0, 4).map((c) => c.url ? <a key={c.item_id} className="small" href={c.url} target="_blank" rel="noreferrer">{c.title || c.url}</a> : <span key={c.item_id} className="small">{c.title || c.item_id}</span>)}</div>
          </article>;
        })}</div>}
      </Section>
      {arr(data.silence).length > 0 && <details className="panel"><summary>Recorded activity gaps</summary><p className="small muted">A gap in collected activity can reflect a collection problem. It is not evidence that an organization has stopped work.</p><ul className="small">{data.silence!.map((value, i) => { const item = obj(value); return <li key={i}>{typeof value === "string" ? readableName(value) : readableName(str(item.key ?? item.lab ?? item.source ?? "Source"))}{item.days_quiet != null ? ` · ${num(item.days_quiet, 1)} days without recorded activity` : ""}</li>; })}</ul><Link to="/intel">Review latest findings →</Link></details>}
    </>}
  </div>;
}
