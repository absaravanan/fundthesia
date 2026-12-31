import { AcceptedHoldings } from "../../components/investments/AcceptedHoldings";
import { FundImplications } from "../../components/investments/FundImplications";
import type { PortfolioSnapshotSummary } from "../../components/investments/types";
import { PortfolioValuations } from "../../components/investments/ValuationOverview";
import { PerformancePanel } from "../../components/investments/PerformancePanel";
import { PortfolioScenarios } from "../../components/investments/PortfolioScenarios";
import { ResourceManager } from "../../components/ResourceManager";
import { PortfolioContext } from "../../components/investments/PortfolioContext";
import { InvestmentReviewWorkspace } from "../../components/investments/InvestmentReviewWorkspace";
import { ResearchReviewQueue } from "../../components/investments/ResearchReviewQueue";
import { viewLabel } from "../../workspace";
import { Select, SelectTrigger, SelectValue, SelectContent, SelectItem } from "../../components/ui/select";
import { ConsoleLink } from "../../components/ConsoleLink";
import { useMemo } from "react";
import { Link, useSearchParams } from "react-router";
import { ExposureGraph } from "../../components/intel/ExposurePath";
import { PillarChip } from "../../components/intel/PillarChip";
import { TickerChip } from "../../components/intel/TickerChip";
import { WatchHistoryNotice } from "../../components/intel/WatchHistoryNotice";
import { Loading, PageHead, Section, SortTh } from "../../components/ui";
import { arr, dt, num, obj, pct, shortId } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { useApp } from "../../context";

interface Position {
  name?: string; asset_class?: string;
  ticker: string; weight?: number | null; since?: string; insights_7d?: number | { up?: number; down?: number } | null; up?: number; down?: number;
  neutral?: number; unknown?: number; mixed?: number;
  theses?: unknown[]; contested?: boolean | number; open_followups?: number; day_move?: number | null; move_5d?: number | null;
}
interface Fund { id: string; name: string; holdings_scope?: string; holdings_as_of?: string; source_url?: string }
interface BookT { accepted_snapshot?: PortfolioSnapshotSummary | null; watch_history_unavailable?: number; positions?: Position[]; fund?: Fund; funds?: Fund[]; review?: { id: string; title?: string; at?: string } | null }
type Key = "ticker" | "weight" | "insights" | "up" | "down" | "followups";

export function SetupCard() {
  return (
    <section className="panel" style={{ borderStyle: "dashed" }} data-testid="book-setup">
      <h3 className="label">No positions loaded</h3>
      <p className="small">Portfolio shows holdings from your configured position sources. Once a source has synced, your
        holdings and related insights show here.</p>
      <ConsoleLink to="/admin/connectors" className="small">Configure holdings sources</ConsoleLink>
    </section>
  );
}

function count(p: Position) {
  const i = p.insights_7d;
  const up = p.up ?? (typeof i === "object" && i ? i.up ?? 0 : 0);
  const down = p.down ?? (typeof i === "object" && i ? i.down ?? 0 : 0);
  const total = typeof i === "number" ? i : up + down;
  return { up, down, total };
}

export default function Book() {
  const [params, setParams] = useSearchParams();
  const { configuration } = useApp();
  const fund = params.get("fund") ?? configuration?.settings.runtime?.portfolio_fund ?? "";
  const fundQuery = fund ? `fund=${encodeURIComponent(fund)}` : "";
  const catalog = useApi<BookT>(`/intel/book?${fundQuery}&include_positions=false${params.get("portfolio_snapshot") ? `&snapshot_id=${encodeURIComponent(params.get("portfolio_snapshot")!)}` : ""}`);
  const [sortValue, changeSort] = useQueryParam("sort", "weight:desc");
  const [sortKey, direction] = sortValue.split(":");
  const sort: { key: Key; dir: 1 | -1 } = { key: (["ticker", "weight", "insights", "up", "down", "followups"].includes(sortKey) ? sortKey : "weight") as Key, dir: direction === "asc" ? 1 : -1 };
  const setSort = (next: { key: Key; dir: 1 | -1 }) => changeSort(`${next.key}:${next.dir === 1 ? "asc" : "desc"}`);
  const [sel, setSel] = useQueryParam("selected");
  const [selectedView, setView] = useQueryParam("view", "holdings");
  const view = ["decisions", "reviews", "scenarios", "performance", "valuations"].includes(selectedView) ? selectedView : "holdings";
  const legacy = useApi<BookT>(catalog.data && !catalog.data.accepted_snapshot && view === "holdings" ? `/intel/book?${fundQuery}` : null);
  const data = catalog.data?.accepted_snapshot ? catalog.data : legacy.data ?? catalog.data;
  const error = catalog.error ?? legacy.error;
  const positions = arr<Position>(data?.positions);
  const rows = useMemo(() => {
    const v = (p: Position): number | string => {
      const c = count(p);
      switch (sort.key) {
        case "ticker": return p.ticker;
        case "weight": return Number(p.weight ?? 0);
        case "insights": return c.total;
        case "up": return c.up;
        case "down": return c.down;
        case "followups": return Number(p.open_followups ?? 0);
      }
    };
    return [...positions].sort((a, b) => { const x = v(a), y = v(b); return (x < y ? -1 : x > y ? 1 : 0) * sort.dir; });
  }, [positions, sort]);
  const selected = rows.some(p => p.ticker === sel) ? sel : rows[0]?.ticker ?? null;
  const detail = useApi<{ exposure?: unknown[] }>(selected ? `/intel/book/${encodeURIComponent(selected)}?${fundQuery}` : null);

  if (!data) return <Loading error={error} />;
  return (
    <div>
      <PageHead title={viewLabel(configuration, "portfolio", "Portfolio")} sub={data.accepted_snapshot ? "Accepted holdings, source coverage and related research." : "Holdings, recent insights and open follow-ups. Counts cover the last 7 days."} />
      <ResourceManager resource="holdings" label="holding" />
      <WatchHistoryNotice count={data.watch_history_unavailable} />
      <section className="panel fund-context">
        <div className="fund-picker"><label htmlFor="book-fund">Fund</label>
          <Select value={(data.fund?.id ?? fund) || undefined} onValueChange={value => { setParams(previous => { const next = new URLSearchParams(previous); if (value === "__none__") next.delete("fund"); else next.set("fund", value); next.delete("selected"); for (const key of [...next.keys()]) if (key.startsWith("valuation_") || key.startsWith("portfolio_")) next.delete(key); return next; }); }}>
            <SelectTrigger id="book-fund" aria-label="Fund"><SelectValue placeholder="Choose a fund" /></SelectTrigger>
            <SelectContent sideOffset={6}><SelectItem value="__none__">Choose a fund</SelectItem>{data.funds?.map(f => <SelectItem key={f.id} value={f.id}>{f.name}</SelectItem>)}</SelectContent>
          </Select>
        </div>
        {data.fund?.holdings_scope === "top_10" && <p className="small">Published top 10 holdings as of {data.fund.holdings_as_of}. This is a partial portfolio disclosure. Prices and signals elsewhere in this demo may be sample data.</p>}
        {data.fund?.holdings_scope === "not_disclosed" && <p className="small">This fund is in the official catalogue. Holdings were not disclosed in the public sources imported.</p>}
        {data.fund?.source_url && <a className="small" href={data.fund.source_url} target="_blank" rel="noreferrer">Official fund source ↗</a>}
      </section>
      {data.fund && <PortfolioContext key={data.fund.id} fundId={data.fund.id} snapshotId={params.get("portfolio_snapshot")} />}
      <div className="section-tabs" role="group" aria-label="Portfolio views"><button aria-pressed={view === "holdings"} onClick={() => setView("holdings")}>Holdings</button><button aria-pressed={view === "valuations"} onClick={() => setView("valuations")}>Valuations</button><button aria-pressed={view === "decisions"} onClick={() => setView("decisions")}>Decisions</button><button aria-pressed={view === "reviews"} onClick={() => setView("reviews")}>Reviews</button><button aria-pressed={view === "scenarios"} onClick={() => setView("scenarios")}>Scenarios</button><button aria-pressed={view === "performance"} onClick={() => setView("performance")}>Performance</button></div>
      {view === "valuations" && data.fund && <PortfolioValuations key={data.fund.id} fundId={data.fund.id} />}
      {view === "decisions" && <InvestmentReviewWorkspace kind="decision" fundId={data.fund?.id} />}
      {view === "reviews" && <ResearchReviewQueue key={data.fund?.id ?? "all"} fundId={data.fund?.id} />}
      {view === "scenarios" && data.fund && <PortfolioScenarios key={data.fund.id} fundId={data.fund.id} />}
      {view === "performance" && data.fund && <PerformancePanel key={data.fund.id} fundId={data.fund.id} />}
      {view === "holdings" && data.accepted_snapshot && data.review && <section className="panel note-strip"><span className="label">Portfolio review · {dt(data.review.at)}</span> <Link to={`/intel/reports/${encodeURIComponent(data.review.id)}`}>{data.review.title ?? "Open review"} →</Link></section>}
      {view === "holdings" && data.accepted_snapshot && data.fund && <AcceptedHoldings key={data.fund.id} fundId={data.fund.id} initialSnapshot={data.accepted_snapshot} />}
      {view === "holdings" && data.fund && <FundImplications key={`research-${data.fund.id}-${params.get("portfolio_snapshot")}`} fundId={data.fund.id} snapshotId={params.get("portfolio_snapshot")} />}
      {view === "holdings" && !data.accepted_snapshot && !legacy.data && <Loading error={legacy.error} />}
      {view === "holdings" && !data.accepted_snapshot && legacy.data && <>
      {data.review && (
        <section className="panel note-strip">
          <span className="label">Portfolio review · {dt(data.review.at)}</span>{" "}
          <Link to={`/intel/reports/${encodeURIComponent(data.review.id)}`}>{data.review.title ?? "Open review"} →</Link>
        </section>
      )}
      {positions.length === 0 ? (data.fund?.holdings_scope === "not_disclosed" ? null : <SetupCard />) : (
        <>
          <section className="panel table-wrap book-table">
            <table>
              <thead><tr>
                <SortTh k="ticker" label="Ticker" sort={sort} setSort={setSort} />
                <SortTh k="weight" label="Weight" sort={sort} setSort={setSort} numeric />
                <th className="n">Day / 5d</th>
                <SortTh k="insights" label="Insights 7d" sort={sort} setSort={setSort} numeric />
                <SortTh k="up" label="▲" sort={sort} setSort={setSort} numeric />
                <SortTh k="down" label="▼" sort={sort} setSort={setSort} numeric />
                <th>Theses</th>
                <SortTh k="followups" label="Open follow-ups" sort={sort} setSort={setSort} numeric />
                <th>Flags</th><th />
              </tr></thead>
              <tbody>
                {rows.map((p) => {
                  const c = count(p);
                  return (
                    <tr key={p.ticker} aria-selected={selected === p.ticker} style={selected === p.ticker ? { background: "var(--panel-2)" } : undefined}>
                      <td><Link to={`/intel/book/${encodeURIComponent(p.ticker)}?${params.toString() || fundQuery}`}><b>{p.name ?? p.ticker}</b></Link>{p.asset_class && <div className="small muted">{p.asset_class}</div>}</td>
                      <td className="n">{pct(p.weight, 1)}</td>
                      <td className="n">{p.day_move != null ? pct(p.day_move, 1) : "–"} / {p.move_5d != null ? pct(p.move_5d, 1) : "–"}</td>
                      <td className="n">{num(c.total)}</td>
                      <td className="n" style={{ color: "var(--agent)" }}>{c.up ? `▲${c.up}` : "–"}</td>
                      <td className="n" style={{ color: "var(--bear)" }}>{c.down ? `▼${c.down}` : "–"}</td>
                      <td><div className="chips" style={{ margin: 0 }}>{arr(p.theses).map((t, k) => typeof t === "string"
                        ? <Link key={k} className="chip" to={`/intel/theses/${encodeURIComponent(shortId(t))}`}>{shortId(t)}</Link>
                        : <PillarChip key={k} {...(obj(t) as { thesis?: string })} />)}</div></td>
                      <td className="n">{num(p.open_followups ?? 0)}</td>
                      <td>{p.contested ? <span className="badge b-contested">Analysis disagrees</span> : null}{Boolean(p.mixed) && <span className="badge">{p.mixed} mixed</span>}{Boolean(p.neutral) && <span className="badge">{p.neutral} neutral</span>}{Boolean(p.unknown) && <span className="badge">{p.unknown} direction unknown</span>}{c.total === 0 && <span className="badge">No related findings</span>}</td>
                      <td><button className="ghost" onClick={() => setSel(p.ticker)} aria-label={`Show exposure map for ${p.ticker}`}>map</button></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </section>
          {selected && (
            <Section title={<>Exposure map · {selected}</>} right={<TickerChip ticker={selected} held />}>
              {!detail.data ? <Loading error={detail.error} /> : <ExposureGraph paths={arr(detail.data.exposure).map((x) => (typeof x === "string" ? x : obj(x))) as never} ticker={selected} />}
              <div className="small muted" style={{ marginTop: 6 }}>How tracked subjects are connected to this holding.</div>
            </Section>
          )}
        </>
      )}
      </>}
    </div>
  );
}
