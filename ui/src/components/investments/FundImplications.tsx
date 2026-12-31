import { useState } from "react";
import { Link } from "react-router";
import { api } from "../../api";
import { dt } from "../../format";
import { useApi } from "../../hooks";
import { Loading } from "../ui";
import { useOpenEvidence } from "../intel/CitationChip";

type Implication = {
  finding_id: string; finding: { claim: string }; snapshot_id: string | null; snapshot_effective_at: string | null;
  assessment_status: string; review_priority: string; reason: string; next_action?: string; limitations: string[];
  sources?: { id: string; value: unknown; url: string | null; source_context?: string | null }[];
  review?: { verdict: string; reason: string };
  exposures: { instrument_id: string; instrument_name: string; holding_status: string; direction: string;
    mechanisms: { mechanism: string; evidence_status: string }[]; next_action?: string; falsifier?: string; horizon?: string }[];
};

export function FundImplications({ fundId, snapshotId }: { fundId: string; snapshotId?: string | null }) {
  const openEvidence = useOpenEvidence();
  const { data, error, reload } = useApi<{ enabled: boolean; items: Implication[]; can_generate?: boolean; scope?: string; reason?: string }>(
    `/intel/portfolio/research?fund_id=${encodeURIComponent(fundId)}${snapshotId ? `&snapshot_id=${encodeURIComponent(snapshotId)}` : ""}`);
  const [busy, setBusy] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  async function generate(item: Implication) {
    setBusy(item.finding_id); setFailure(null);
    try {
      const result = await api.post<Implication>("/intel/portfolio/research/generate", {
        fund_id: fundId, finding_id: item.finding_id, snapshot_id: item.snapshot_id,
      });
      if (result.assessment_status === "pending") setFailure(result.reason);
      reload();
    } catch (error) { setFailure(error instanceof Error ? error.message : "Research could not complete."); }
    finally { setBusy(null); }
  }
  if (!data) return <section className="panel"><Loading error={error} /></section>;
  if (!data.enabled) return null;
  return <section className="panel stack" aria-label="Fund research implications">
    <h2>Developments and portfolio implications</h2>
    <p className="small muted">Potential implications for dated disclosed holdings. Research judgments do not establish current positions or forecast portfolio returns.</p>
    {failure && <p role="alert" className="error-box">{failure}</p>}
    {!data.items.length && <p className="small muted">No eligible findings are available in this window.</p>}
    {data.items.map(item => <article className="panel stack" key={item.finding_id}>
      <Link to={`/intel/insights/${encodeURIComponent(item.finding_id)}`}>{item.finding.claim}</Link>
      <div className="row"><span className="badge">{item.assessment_status === "pending" ? "Awaiting research" : `${item.review_priority} priority`}</span>
        {item.snapshot_effective_at && <span className="small muted">Holdings disclosed as of {dt(item.snapshot_effective_at)}</span>}</div>
      <p>{item.reason}</p>
      {item.next_action && <p><strong>Next action:</strong> {item.next_action}</p>}
      {!!item.sources?.length && <details><summary>Source evidence ({item.sources.length})</summary><ul>{item.sources.map((source, index) => <li key={source.id}>
        <button className="text-link" onClick={() => openEvidence(source.id)}>Inspect source {index + 1}</button>
        {typeof source.value === "string" && <blockquote className="small">{source.value}</blockquote>}
        {source.source_context && <details><summary>Surrounding source text</summary><p className="small">{source.source_context}</p></details>}
        {source.url && /^https?:\/\//.test(source.url) && <a className="small" href={source.url} target="_blank" rel="noreferrer">Original publication ↗</a>}
      </li>)}</ul></details>}
      {item.exposures.map(exposure => <div key={exposure.instrument_id} className="stack">
        <p><strong>{exposure.instrument_name}</strong> · {exposure.holding_status === "held" ? "Disclosed holding" : "Holding status unknown"} · {exposure.direction} implication</p>
        {exposure.mechanisms.map((mechanism, index) => <p key={index} className="small">{mechanism.mechanism} <span className="badge">{mechanism.evidence_status}</span></p>)}
        {exposure.horizon && <p className="small">Horizon: {exposure.horizon}</p>}
        {exposure.next_action && <p className="small">Investigate: {exposure.next_action}</p>}
        {exposure.falsifier && <p className="small muted">Would weaken this interpretation: {exposure.falsifier}</p>}
      </div>)}
      {item.limitations.length > 0 && <details><summary>Evidence and coverage limits</summary>{item.review && <p className="small"><strong>Model evidence review: {item.review.verdict}.</strong> {item.review.reason}</p>}<ul className="small">{item.limitations.map(value => <li key={value}>{value}</li>)}</ul></details>}
      {data.can_generate && item.assessment_status === "pending" && <button disabled={busy !== null || !item.snapshot_id} onClick={() => generate(item)}>
        {busy === item.finding_id ? "Investigating…" : "Assess for this fund"}</button>}
    </article>)}
    <p className="small muted">{data.scope}</p>
  </section>;
}
