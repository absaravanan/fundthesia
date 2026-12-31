import { RecordedPilots } from "../../components/investments/RecordedPilots";
import { ResourceManager } from "../../components/ResourceManager";
import { Link } from "react-router";
import { RuleTable, type RuleT } from "../../components/intel/RuleTable";
import { Empty, Loading, PageHead, Section, Tabs } from "../../components/ui";
import { arr, dt, num, obj, pct, str } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { ResearchEvaluation } from "../../components/investments/ResearchEvaluation";
import { ForecastEvaluation } from "../../components/investments/ForecastEvaluation";
import { WorkflowValue } from "../../components/investments/WorkflowValue";

interface QualityT {
  rule_hits?: Record<string, unknown>; suppressed_by_rule?: { step?: string; rule?: string; count?: number }[];
  scorecards?: { dim?: string; key?: string; n?: number; brier?: number | null; hit?: number | null; weight?: number | null; proposed?: number | null }[];
  trials?: Record<string, unknown>[]; evals?: { id?: string; suite?: string; passed?: boolean | null; metrics?: Record<string, unknown>; fingerprint?: string; at?: string }[];
}

function Scorecard({ q }: { q: QualityT }) {
  const cards = arr<NonNullable<QualityT["scorecards"]>[number]>(q.scorecards);
  const dims = Array.from(new Set(cards.map((c) => c.dim ?? "other")));
  return (
    <>
      {cards.length === 0 ? <Empty>No settled forecasts yet; scorecards appear once calls settle.</Empty> : dims.map((d) => (
        <Section key={d} title={`Scorecard · ${d.replace(/_/g, " ")}`}>
          <div className="table-wrap"><table>
            <thead><tr><th>Key</th><th className="n">n</th><th className="n">Brier</th><th className="n">Hit rate</th><th className="n">Weight</th><th className="n">Proposed</th><th>Interpretation</th></tr></thead>
            <tbody>{cards.filter((c) => (c.dim ?? "other") === d).map((c, k) => (
              <tr key={k}>
                <td className="mono">{c.key}</td><td className="n">{num(c.n)}</td><td className="n">{num(c.brier, 3)}</td><td className="n">{c.hit == null ? "–" : pct(c.hit)}</td>
                <td className="n">{num(c.weight, 2)}</td>
                <td className="n">{c.proposed != null && c.proposed !== c.weight ? <b>{num(c.proposed, 2)}</b> : num(c.proposed, 2)}</td>
                <td><span className="badge warn">Descriptive history · skill not established</span></td>
              </tr>
            ))}</tbody>
          </table></div>
        </Section>
      ))}
      <div className="cols-2">
        <Section title="Rule hits">
          {Object.keys(obj(q.rule_hits)).length === 0 ? <div className="small muted">No hits recorded.</div> : (
            <table><tbody>{Object.entries(obj(q.rule_hits)).map(([k, v]) => <tr key={k}><td className="mono small">{k}</td><td className="n">{typeof v === "object" ? str(v) : num(v)}</td></tr>)}</tbody></table>
          )}
        </Section>
        <Section title="Excluded by rule">
          {arr(q.suppressed_by_rule).length === 0 ? <div className="small muted">Nothing suppressed.</div> : (
            <table><thead><tr><th>Stage</th><th>Rule</th><th className="n">Count</th></tr></thead>
              <tbody>{arr<NonNullable<QualityT["suppressed_by_rule"]>[number]>(q.suppressed_by_rule).map((r, k) => (
                <tr key={k}><td>{r.step}</td><td><Link to={`/system/filtered?step=${encodeURIComponent(r.step ?? "")}&rule=${encodeURIComponent(r.rule ?? "")}`}><code>{r.rule}</code></Link></td><td className="n">{num(r.count)}</td></tr>
              ))}</tbody></table>
          )}
        </Section>
      </div>
    </>
  );
}

function Rules() {
  const { data, error } = useApi<RuleT[]>("/system/quality/rules");
  if (!data) return <Loading error={error} />;
  if (!arr(data).length) return <Empty>No rule tables loaded.</Empty>;
  return <>{arr<RuleT>(data).map((r, k) => <RuleTable key={r.key ?? k} rule={r} />)}</>;
}

function Trials({ fallback }: { fallback?: Record<string, unknown>[] }) {
  const { data, error } = useApi<Record<string, unknown>[]>("/system/quality/trials");
  const rows = data ? arr<Record<string, unknown>>(data) : arr<Record<string, unknown>>(fallback);
  if (!data && !fallback) return <Loading error={error} />;
  if (!rows.length) return <Empty>No experiment decisions are recorded in this workspace.</Empty>;
  return (
    <section className="panel table-wrap">
      <table><thead><tr><th>When</th><th>Hypothesis</th><th>Change</th><th>Comparison</th><th>Decision</th></tr></thead>
        <tbody>{rows.map((t, k) => {
          const d = str(t.decision ?? t.verdict);
          return (
            <tr key={str(t.id ?? k)}>
              <td className="num small muted">{dt(t.at ?? t.created_at)}</td>
              <td>{str(t.hypothesis)}</td>
              <td className="mono small">{str(t.change ?? t.rule ?? t.key ?? "")}</td>
              <td><div>{str(t.metric) || "Metric not recorded"}</div>{t.champion && t.challenger ? <div className="small">{str(obj(t.champion).name) || "Before"}: {obj(t.champion).supported != null ? `${obj(t.champion).supported}/${obj(t.champion).total}` : str(obj(t.champion).value)} → {str(obj(t.challenger).name) || "After"}: {obj(t.challenger).supported != null ? `${obj(t.challenger).supported}/${obj(t.challenger).total}` : str(obj(t.challenger).value)}</div> : <div className="small">{Object.entries(obj(t.metrics ?? t.result)).map(([a, b]) => `${a} ${typeof b === "number" ? num(b, 3) : str(b)}`).join(" · ") || "No measured comparison"}</div>}</td>
              <td><span className={`badge ${/adopt|accept|pass|keep/i.test(d) ? "ok" : /reject|fail|revert/i.test(d) ? "bad" : ""}`}>{d || "pending"}</span>{Boolean(t.reason) && <p className="small muted">{str(t.reason)}</p>}{Boolean(t.decided_by) && <p className="small muted">{str(t.decided_by)}</p>}</td>
            </tr>
          );
        })}</tbody></table>
    </section>
  );
}

function EvalMetrics({ value }: { value?: Record<string, unknown> }) {
  const entries = Object.entries(obj(value));
  if (!entries.length) return <span className="muted">No metrics recorded.</span>;
  const detailed = entries.filter(([, v]) => v !== null && typeof v === "object");
  return <div className="eval-metrics">
    <div className="metric-values">{entries.filter(([, v]) => v === null || typeof v !== "object").map(([key, v]) => <div key={key}><span>{key.replace(/_/g, " ")}</span><strong>{typeof v === "number" ? num(v, Number.isInteger(v) ? 0 : 3) : str(v) || "–"}</strong></div>)}</div>
    {detailed.length > 0 && <details><summary>Detailed metrics ({detailed.length})</summary><div className="metric-details">{detailed.map(([key, v]) => <details key={key}><summary>{key.replace(/_/g, " ")}</summary><pre>{JSON.stringify(v, null, 2)}</pre></details>)}</div></details>}
  </div>;
}

function Evals({ q }: { q: QualityT }) {
  const rows = arr<NonNullable<QualityT["evals"]>[number]>(q.evals);
  if (!rows.length) return <Empty><h2>Not evaluated</h2><p>No engineering verification receipts are recorded in this workspace. Import a test or integrity receipt with its source hash, execution context and result.</p></Empty>;
  return (
    <section className="panel table-wrap evals-table">
      <table><thead><tr><th>Suite</th><th>Result</th><th>Metrics</th><th>Fingerprint</th><th>When</th></tr></thead>
        <tbody>{rows.map((e, k) => (
          <tr key={e.id ?? k}>
            <td><strong>{str(e.metrics?.title) || e.suite}</strong><div className="mono small muted">{e.suite}</div></td>
            <td>{e.metrics?.status === "passed_with_limitation" ? <span className="badge warn">Passed with limitation</span> : e.passed == null ? <span className="badge">measured</span> : e.passed ? <span className="badge ok">✓ passed</span> : <span className="badge bad">✕ failed</span>}</td>
            <td><EvalMetrics value={e.metrics} /></td>
            <td><code>{str(e.fingerprint).slice(0, 12)}</code></td>
            <td className="num small muted">{dt(e.at)}</td>
          </tr>
        ))}</tbody></table>
    </section>
  );
}

export default function Quality({ defaultTab = "research" }: { defaultTab?: string }) {
  const { data, error } = useApi<QualityT>("/system/quality");
  const [requestedTab, setTab] = useQueryParam("tab", defaultTab);
  const tab = requestedTab === "pilots" ? "research" : ["research", "workflow", "score", "rules", "trials", "evals"].includes(requestedTab) ? requestedTab : defaultTab;
  return (
    <div>
      <PageHead title="Quality & evaluation" sub="Inspect recorded results, evidence and uncertainty. Keep AI judgments separate from human review." />
      {tab === 'score' && data && !arr(data.scorecards).length && (
        <div className="panel small muted">No legacy forecast scorecards are available. Registered forecast evaluations appear below.</div>
      )}
      <Tabs tabs={[["research", "Research usefulness"], ["workflow", "Workflow value"], ["score", "Forecast outcomes"], ["rules", "Rules"], ["trials", "Experiments"], ["evals", "Engineering checks"]]} value={tab} onChange={setTab} />
      {tab === "rules" && <ResourceManager resource="rules" label="research rules" />}
      {tab === "trials" && <><RecordedPilots view="experiments" /><details className="panel"><summary>Configure an experiment</summary><ResourceManager resource="experiments" label="experiment" /></details></>}
      {tab === "evals" && <p className="permission-notice">These receipts verify software behavior and artifact reproducibility. Passing checks does not validate research usefulness, predictive skill or investment returns.</p>}
      {tab === "research" ? <div className="stack"><RecordedPilots /><Section title="Human research review"><ResearchEvaluation /></Section></div> : tab === "workflow" ? <WorkflowValue /> : tab === "rules" ? <Rules /> : tab === "score" ? <><ForecastEvaluation /><details className="panel"><summary>Legacy descriptive scorecards</summary><p className="permission-notice">Legacy descriptive history may combine horizons and related stories. Sample exclusions, uncertainty and out-of-sample controls are not established. Counts, hit rates and Brier scores alone do not demonstrate calibration or predictive skill.</p>{data ? <Scorecard q={data} /> : <Loading error={error} />}</details></> : !data ? <Loading error={error} /> : tab === "trials" ? <Trials fallback={data.trials} /> : <Evals q={data} />}
    </div>
  );
}
