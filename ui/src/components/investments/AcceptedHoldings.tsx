import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { dt } from "../../format";
import { useApi } from "../../hooks";
import { TableRegion, Loading, Section } from "../ui";
import { financialPercent, type ImportedPosition, type PortfolioSnapshotSummary } from "./types";

interface PositionsPage {
  snapshot: PortfolioSnapshotSummary; items: ImportedPosition[]; matched_position_count: number;
  next_cursor: string | null; knowledge_cutoff: string; qualification: string;
}

export function AcceptedHoldings({ fundId, initialSnapshot }: { fundId: string; initialSnapshot: PortfolioSnapshotSummary }) {
  const [params, setParams] = useSearchParams();
  const snapshotId = params.get("portfolio_snapshot") ?? initialSnapshot.id;
  const cursor = params.get("portfolio_positions_cursor") ?? "";
  const query = params.get("portfolio_query") ?? "", asset = params.get("portfolio_asset") ?? "";
  const ordering = params.get("portfolio_order") ?? "weight:desc";
  const [sort, direction] = ["weight:desc", "weight:asc", "instrument:asc", "instrument:desc"].includes(ordering) ? ordering.split(":") : ["weight", "desc"];
  const [draft, setDraft] = useState(query), [historyOpen, setHistoryOpen] = useState(false), [historyCursor, setHistoryCursor] = useState("");
  const [previousPages, setPreviousPages] = useState<string[]>([]);
  const args = new URLSearchParams({ fund_id: fundId, sort, direction, query, limit: "50" });
  if (asset) args.set("asset_class", asset);
  if (cursor) args.set("cursor", cursor);
  const resource = useApi<PositionsPage>(`/intel/portfolio/snapshots/${encodeURIComponent(snapshotId)}/positions?${args}`);
  const history = useApi<{ items: PortfolioSnapshotSummary[]; next_cursor: string | null; knowledge_cutoff: string; ordering: string }>(historyOpen ? `/intel/portfolio/snapshot-history?fund_id=${encodeURIComponent(fundId)}&limit=10${historyCursor ? `&cursor=${encodeURIComponent(historyCursor)}` : ""}` : null);
  function change(field: string, value: string) {
    setPreviousPages([]);
    setParams(old => { const next = new URLSearchParams(old); value ? next.set(field, value) : next.delete(field); next.delete("portfolio_positions_cursor"); return next; });
  }
  function page(value: string) { setParams(old => { const next = new URLSearchParams(old); value ? next.set("portfolio_positions_cursor", value) : next.delete("portfolio_positions_cursor"); return next; }); }
  function positionURL(row: ImportedPosition) {
    const next = new URLSearchParams({ fund: fundId, portfolio_snapshot: snapshotId });
    return `/intel/book/${encodeURIComponent(row.instrument_id)}?${next}`;
  }
  const data = resource.data;
  useEffect(() => {
    if (data && !params.get('portfolio_snapshot')) {
      setParams(old => { const next = new URLSearchParams(old); next.set('portfolio_snapshot', data.snapshot.id); return next; }, { replace: true });
    }
  }, [data, params, setParams]);
  return <Section title="Accepted holdings"><div className="stack">
    <p className="small muted">Review exact imported positions and open their related research. Imported market values retain their local currency and source date; price and FX coverage is qualified separately.</p>
    <details onToggle={event => setHistoryOpen(event.currentTarget.open)}><summary>Choose an accepted snapshot</summary>
      {history.data ? <div className="stack"><p className="small muted">{history.data.ordering} History cutoff {dt(history.data.knowledge_cutoff)}.</p>{history.data.items.map(row => <div className="panel row between" key={row.id}><span>{row.source_name} · Holdings {dt(row.effective_at)} · Accepted {dt(row.recorded_at)} · {row.position_count} positions · {row.scope.replaceAll("_", " ")}{row.coverage.sample_inputs ? " · Sample inputs" : ""}</span><button disabled={row.id === snapshotId} onClick={() => change("portfolio_snapshot", row.id)}>{row.id === snapshotId ? "Selected" : "View snapshot"}</button></div>)}{history.data.next_cursor && <button onClick={() => setHistoryCursor(history.data!.next_cursor!)}>Older acceptances</button>}{historyCursor && <button onClick={() => setHistoryCursor("")}>Newest acceptances</button>}</div> : historyOpen && <Loading error={history.error} />}
      {params.get("portfolio_snapshot") && <button onClick={() => change("portfolio_snapshot", "")}>Latest eligible snapshot</button>}
    </details>
    <form className="row" onSubmit={event => { event.preventDefault(); change("portfolio_query", draft.trim()); }}><label>Name, ticker or instrument ID<input value={draft} maxLength={200} onChange={event => setDraft(event.target.value)} /></label><button type="submit">Find positions</button>{query && <button type="button" onClick={() => { setDraft(""); change("portfolio_query", ""); }}>Clear search</button>}<label>Order<select value={`${sort}:${direction}`} onChange={event => change("portfolio_order", event.target.value)}><option value="weight:desc">Largest signed weight first</option><option value="weight:asc">Smallest signed weight first</option><option value="instrument:asc">Instrument ID ascending</option><option value="instrument:desc">Instrument ID descending</option></select></label><label>Asset class<input value={asset} maxLength={100} placeholder="All classes" onChange={event => change("portfolio_asset", event.target.value)} /></label></form>
    {!data ? <Loading error={resource.error} /> : <>
      <p className="small">{data.matched_position_count} matching positions of {data.snapshot.position_count} in the accepted snapshot · Holdings effective {dt(data.snapshot.effective_at)} · Recorded {dt(data.snapshot.recorded_at)} · {data.snapshot.source_name}.</p>
      {data.snapshot.source_provenance?.currency_basis === "fund_NAV_reporting_currency" && <p className="small muted">Currency is the fund’s NAV reporting currency; security trading currencies and market values were not supplied in this public disclosure.</p>}
      {data.snapshot.coverage.sample_inputs && <span className="badge warn">Sample holdings</span>}
      <p className="small muted">{data.qualification} Page knowledge cutoff {dt(data.knowledge_cutoff)}. Research links retain this exact accepted snapshot; saved models and reviews keep their own selected inputs.</p>
      {data.items.length ? <TableRegion label="Accepted holdings table"><table><thead><tr><th>Instrument</th><th>Asset class</th><th>{data.snapshot.source_provenance?.currency_basis === "fund_NAV_reporting_currency" ? "Fund reporting currency" : "Local currency"}</th><th>{data.snapshot.source_provenance?.extraction === "curated_catalogue_checked_against_pinned_pdf" ? "Declared NAV weight" : "Signed NAV weight"}</th><th>Imported quantity</th><th>Imported market value</th><th /></tr></thead><tbody>{data.items.map(row => <tr key={row.instrument_id}><td><b>{row.name}</b><div className="small muted">{row.ticker ?? row.instrument_id}</div></td><td>{row.asset_class}</td><td>{row.currency}</td><td>{financialPercent(row.weight, 4)}<div className="small muted">Fraction {row.weight}</div></td><td>{row.quantity ?? "Not supplied"}</td><td>{row.market_value ?? "Not supplied"}</td><td><Link to={positionURL(row)}>Open research →</Link></td></tr>)}</tbody></table></TableRegion> : <p>No positions match these filters in the selected snapshot. Undisclosed holdings remain unknown.</p>}
      <div className="row">{previousPages.length > 0 && <button onClick={() => { const trail = [...previousPages]; page(trail.pop() ?? ""); setPreviousPages(trail); }}>Previous positions</button>}{data.next_cursor && <button onClick={() => { setPreviousPages(old => [...old, cursor]); page(data.next_cursor!); }}>More positions</button>}{cursor && <button onClick={() => { setPreviousPages([]); page(""); }}>First positions</button>}</div>
      <details><summary>Accepted source details</summary><p className="small muted">Snapshot {data.snapshot.id} · Import {data.snapshot.import_id} · Accepted by {data.snapshot.accepted_by} · Input fingerprint {data.snapshot.input_hash}.</p></details>
    </>}
    {resource.error && cursor && <button onClick={() => { setPreviousPages([]); page(''); }}>Return to first positions</button>}
  </div></Section>;
}
