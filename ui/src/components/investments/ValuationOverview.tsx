import { ModelInputLinks, type ModelInputLink } from "./ValuationInputLinks";
import { useState } from "react";
import { Link } from "react-router";
import { dt } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { Loading, Section } from "../ui";
import { ValuationResults, type ValuationResult } from "./ValuationPanel";

interface ModelSummary {
  id: string; model_id: string; fund_id: string; instrument_id: string; title: string; visibility: string; recorded_at: string;
  template: string; currency: string; sample_inputs: boolean; input_links: ModelInputLink[];
  latest_run_unavailable?: boolean;
  latest_run: null | { id: string; recorded_at: string; knowledge_cutoff: string; content_hash: string; result: ValuationResult;
    snapshot_id: string; holdings_effective_at: string; matches_selected_snapshot: boolean | null; sample_inputs: boolean;
    price_date: string | null; dependency_status: { warnings: { message: string }[] } };
}
function modelURL(model: ModelSummary) {
  const params = new URLSearchParams({ fund: model.fund_id, valuation_model: model.id });
  if (model.latest_run) params.set("valuation_run", model.latest_run.id);
  return `/intel/book/${encodeURIComponent(model.instrument_id)}?${params}#valuation`;
}
function ModelCard({ model }: { model: ModelSummary }) {
  const run = model.latest_run;
  return <section className="panel stack"><div className="row"><b>{model.title}</b><span className="badge">{model.visibility}</span>{(model.sample_inputs || run?.sample_inputs) && <span className="badge warn">Sample inputs</span>}</div><p className="small">{model.template === "equity_fcff_dcf/v1" ? "FCFF DCF · present value" : "Equity multiple · future exit case"} · {model.currency} · {model.instrument_id} · Model revision {dt(model.recorded_at)}.</p>
    {run ? <><p className="small">Latest saved run of this model revision: <b>{run.result.status.replaceAll("_", " ")}</b> · Saved {dt(run.recorded_at)} · Knowledge cutoff {dt(run.knowledge_cutoff)} · Price date {run.price_date ?? "Unavailable"}.</p>{run.matches_selected_snapshot === false && <p className="banner small">This saved run uses a different accepted snapshot. It remains historical context and has not been rebased.</p>}<details><summary>Exact saved valuation and sensitivity</summary><ValuationResults result={run.result} /><p className="small muted">Run snapshot {run.snapshot_id} · Holdings effective {dt(run.holdings_effective_at)} · Fingerprint {run.content_hash}.</p></details>{run.dependency_status.warnings.map((warning, index) => <p className="banner small" key={index}>{warning.message}</p>)}</> : <p className="banner small">{model.latest_run_unavailable ? "The latest saved result is unavailable under current source access. Earlier results are not substituted." : "This model revision has no visible saved run. A result from an older revision is not substituted."}</p>}
    <details><summary>Approved assumptions and affected inputs ({model.input_links.length})</summary><ModelInputLinks links={model.input_links} fundId={model.fund_id} /></details><Link to={modelURL(model)}>Open exact model{run ? " and saved run" : " revision"}</Link>
  </section>;
}
interface Summary {
  snapshot: null | { id: string; source_name: string; effective_at: string; recorded_at: string; scope: string; base_currency: string; sample: boolean };
  coverage: null | { accepted_position_count: number; supported_equity_position_count: number; equity_positions_with_visible_model: number; equity_positions_without_visible_model: number; known_equity_gross_weight: string; gross_weight_with_visible_model: string; qualification: string };
  items: { instrument_id: string; name: string; ticker: string | null; asset_class: string; currency: string; weight: string; supported: boolean; model_count: number; unavailable_models_in_selection?: number; models: ModelSummary[] }[];
  next_cursor: string | null; knowledge_cutoff: string; qualification?: string; models_per_position_limit?: number;
}
function CandidateValuations({ fundId, snapshotId, cutoff }: { fundId: string; snapshotId: string; cutoff: string }) {
  const [open, setOpen] = useState(false), [cursor, setCursor] = useState("");
  const models = useApi<{ items: ModelSummary[]; qualification: string; next_cursor: string | null }>(open ? `/intel/investments/valuation/candidate-models?fund_id=${encodeURIComponent(fundId)}&snapshot_id=${encodeURIComponent(snapshotId)}&as_of=${encodeURIComponent(cutoff)}&limit=10${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}` : null);
  return <details onToggle={event => setOpen(event.currentTarget.open)}><summary>Models outside disclosed holdings</summary><div className="stack">{models.data ? <><p className="small muted">{models.data.qualification}</p>{models.data.items.length === 0 && <p className="small muted">No currently readable model lineages on this page.</p>}{models.data.items.map(model => <ModelCard key={model.id} model={model} />)}{models.data.next_cursor && <button onClick={() => setCursor(models.data!.next_cursor!)}>Older candidate model lineages</button>}</> : <Loading error={models.error} />}{cursor && <button onClick={() => setCursor("")}>Newest candidate models</button>}</div></details>;
}

export function PortfolioValuations({ fundId }: { fundId: string }) {
  const [cursor, setCursor] = useQueryParam("valuation_summary_cursor");
  const [snapshotId] = useQueryParam("portfolio_snapshot");
  const summary = useApi<Summary>(`/intel/investments/valuation/portfolio-summary?fund_id=${encodeURIComponent(fundId)}${snapshotId ? `&snapshot_id=${encodeURIComponent(snapshotId)}` : ""}&limit=10${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`);
  const data = summary.data;
  return <Section title="Valuation coverage"><div className="stack"><p className="small muted">Review current model lineages and their latest authorized saved runs against accepted holdings. DCF values, future exit values, currencies and horizons remain separate; there is no combined fund valuation or predicted return.</p>{!data ? <Loading error={summary.error} /> : !data.snapshot || !data.coverage ? <p>{data.qualification}</p> : <>
    {data.snapshot.sample && <span className="badge warn">Sample portfolio inputs</span>}<p className="small">{data.snapshot.source_name} · Effective {dt(data.snapshot.effective_at)} · Recorded {dt(data.snapshot.recorded_at)} · {data.snapshot.scope.replaceAll("_", " ")} · {data.snapshot.base_currency}.</p>
    <p>{data.coverage.equity_positions_with_visible_model} of {data.coverage.supported_equity_position_count} disclosed equity holdings have a recorded model for your account; {data.coverage.equity_positions_without_visible_model} have none. Known equity gross weight {(Number(data.coverage.known_equity_gross_weight) * 100).toFixed(2)}% of NAV; gross weight with a recorded model {(Number(data.coverage.gross_weight_with_visible_model) * 100).toFixed(2)}% of NAV.</p><p className="small muted">{data.coverage.qualification}</p>
    <CandidateValuations key={`${data.snapshot.id}:${data.knowledge_cutoff}`} fundId={fundId} snapshotId={data.snapshot.id} cutoff={data.knowledge_cutoff} />
    {data.items.map(position => <section className="panel stack" key={position.instrument_id}><h3>{position.ticker ?? position.name} · {(Number(position.weight) * 100).toFixed(2)}% of NAV</h3><p className="small muted">{position.asset_class} · {position.currency} · {position.model_count} recorded current model lineages.</p>{!position.supported && <p className="small">The configured equity multiple and FCFF DCF templates do not apply to this holding type.</p>}{position.supported && position.model_count === 0 && <p className="banner small">No visible model for this disclosed holding.</p>}{!!position.unavailable_models_in_selection && <p className="banner small">Unavailable newest model lineages under current source access: {position.unavailable_models_in_selection}. Older models are not substituted.</p>}{position.models.map(model => <ModelCard key={model.id} model={model} />)}{position.model_count > position.models.length && <p className="small muted">Readable models shown from the newest lineages: {position.models.length}. Open the position to browse all authorized model revisions.</p>}<Link to={`/intel/book/${encodeURIComponent(position.instrument_id)}?fund=${encodeURIComponent(fundId)}#valuation`}>Open position and model catalogue</Link></section>)}
    <p className="small muted">Page knowledge cutoff {dt(data.knowledge_cutoff)}. Coverage is for the complete selected disclosed snapshot, independently of this page.</p>{data.next_cursor && <button onClick={() => setCursor(data.next_cursor!)}>More holdings</button>}
  </>}{cursor && <button onClick={() => setCursor("")}>Newest portfolio coverage</button>}</div></Section>;
}
export function ThesisValuations({ fundId, thesisId }: { fundId: string; thesisId: string }) {
  const [cursor, setCursor] = useQueryParam("valuation_thesis_cursor");
  const models = useApi<{ items: ModelSummary[]; next_cursor: string | null; knowledge_cutoff: string }>(fundId ? `/intel/investments/valuation/thesis-models?fund_id=${encodeURIComponent(fundId)}&thesis_id=${encodeURIComponent(thesisId)}&limit=10${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}` : null);
  return <Section title="Assumptions used in valuation models"><div className="stack">{!fundId ? <p className="small muted">Select a fund to review its models linked to approved thesis assumptions.</p> : !models.data ? <Loading error={models.error} /> : <><p className="small muted">Current model revisions with explicit approved assumption links for this fund and thesis. Linked input values remain analyst assumptions; no financial input is changed automatically.</p>{models.data.items.length === 0 && <p className="small muted">No authorized current model links on this page. Earlier removed links remain in model revision history.</p>}{models.data.items.map(model => <ModelCard key={model.id} model={model} />)}{models.data.next_cursor && <button onClick={() => setCursor(models.data!.next_cursor!)}>Older linked model lineages</button>}</>}{cursor && <button onClick={() => setCursor("")}>Newest model links</button>}</div></Section>;
}
