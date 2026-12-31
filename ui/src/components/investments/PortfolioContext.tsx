import { ConsoleLink } from "../ConsoleLink";
import { Loading } from "../ui";
import { dt } from "../../format";
import { useApi } from "../../hooks";
import { financialPercent, type PortfolioSummaryData } from "./types";

export function PortfolioContext({ fundId, snapshotId }: { fundId: string; snapshotId?: string | null }) {
  const { data, error, reload } = useApi<PortfolioSummaryData>(`/intel/portfolio/summary?fund_id=${encodeURIComponent(fundId)}${snapshotId ? `&snapshot_id=${encodeURIComponent(snapshotId)}` : ""}`);
  if (!data) return <section className="panel"><Loading error={error} />{error && <button onClick={reload}>Retry portfolio context</button>}</section>;
  const { snapshot, coverage } = data;
  return <section className="panel stack" aria-label="Portfolio data coverage">
    <div className="row between"><h2 className="label">Portfolio data</h2><div className="row">
      {coverage.sample_inputs && <span className="badge warn">Sample inputs</span>}
      <span className={`badge ${coverage.freshness_status === "stale" ? "warn" : ""}`}>{coverage.freshness_status === "stale" ? "Stale holdings" : snapshot ? "Accepted snapshot" : "Not reconciled"}</span>
    </div></div>
    {snapshot ? <>
      <p className="small">Holdings effective {dt(snapshot.effective_at)} · Recorded {dt(snapshot.recorded_at)} · {snapshot.source_name} · {snapshot.base_currency}</p>
      {snapshot.source_provenance?.url && /^https?:\/\//.test(snapshot.source_provenance.url) && <p className="small"><a href={snapshot.source_provenance.url} target="_blank" rel="noreferrer">Public disclosure ↗</a>{snapshot.source_provenance.page ? ` · page ${snapshot.source_provenance.page}` : ""}</p>}
      {snapshot.source_provenance?.publication_date_status === "not_established" && <p className="small muted">The source publication date is not established. This imported snapshot does not prove what was publicly known before it was captured.</p>}
      {snapshot.source_provenance?.extraction === "curated_catalogue_checked_against_pinned_pdf" && <p className="small muted">NAV-weight basis and security classifications come from the accepted curated import. The linked document supports the reported names and percentages; fund implications depend on the declared import basis.</p>}
      <div className="row" style={{ flexWrap: "wrap", gap: 18 }}>
        <span className="small">{coverage.holdings_scope === "complete_snapshot" ? "Complete holdings snapshot" : "Partial holdings disclosure"}</span>
        {snapshot.exposure_basis === "long_only" ? <><span className="small">Known weight {financialPercent(coverage.known_weight_fraction)}</span><span className="small">Undisclosed {financialPercent(coverage.undisclosed_weight_fraction)}</span></>
          : <><span className="small">Gross exposure {financialPercent(coverage.gross_exposure)}</span><span className="small">Net exposure {financialPercent(coverage.net_exposure)}</span></>}
        <span className="small">Reconciled price coverage {financialPercent(coverage.priced_weight_fraction)}</span>
      </div>
    </> : <p className="small">These holdings have no accepted reconciliation snapshot.</p>}
    <ul className="small muted">{coverage.limitations.map(limit => <li key={limit}>{limit}</li>)}</ul>
    {data.can_import && <ConsoleLink to={`/admin/connectors?portfolio_fund=${encodeURIComponent(fundId)}#portfolio-imports`} className="small">Review or import portfolio snapshots →</ConsoleLink>}
  </section>;
}
