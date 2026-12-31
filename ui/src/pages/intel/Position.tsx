import { ResearchAction } from "../../components/intel/ResearchAction";
import { ResourceManager } from "../../components/ResourceManager";
import { ValuationPanel } from "../../components/investments/ValuationPanel";
import { FinancialMetrics } from "../../components/investments/FinancialMetrics";
import { InvestmentReviewWorkspace } from "../../components/investments/InvestmentReviewWorkspace";
import { Link, useParams, useSearchParams } from "react-router";
import type { Card, ExposurePathT } from "../../api";
import { CruxRow } from "../../components/intel/CruxRow";
import { WatchHistoryNotice } from "../../components/intel/WatchHistoryNotice";
import { ExposureGraph, ExposurePath } from "../../components/intel/ExposurePath";
import { InsightCard } from "../../components/intel/InsightCard";
import { PillarChip } from "../../components/intel/PillarChip";
import { Empty, Loading, PageHead, Section } from "../../components/ui";
import { useApp } from "../../context";
import { ARROW, arr, dirOf, obj, pct, shortId, str } from "../../format";
import { useApi } from "../../hooks";

interface PositionT {
  watch_history_unavailable?: number;
  name?: string; source?: string; source_url?: string; instrument_id?: string; holdings_as_of?: string;
  sample_holdings?: boolean; research_identity_warning?: string | null;
  snapshot_id?: string | null; holding_status?: string; ticker?: string; held?: boolean; weight?: number | null; theses?: unknown[]; exposure?: (ExposurePathT | string)[]; insights?: Card[];
  cruxes?: unknown[]; settled?: { insight_id?: string; direction?: string; horizon_days?: number; source?: string; outcome?: unknown }[];
  no_lab_signal?: boolean;
}

function outcome(o: unknown): { label: string; cls: string } {
  if (o == null) return { label: "pending", cls: "" };
  const v = obj(o);
  const hit = typeof o === "boolean" ? o : v.hit;
  const ret = v.return ?? v.abnormal_return ?? v.ret;
  const label = `${hit === true ? "✓ hit" : hit === false ? "✕ miss" : str(o)}${ret != null ? ` (${pct(ret, 1)})` : ""}`;
  return { label, cls: hit === true ? "ok" : hit === false ? "bad" : "" };
}

export default function Position() {
  const { ticker = "" } = useParams();
  const [params] = useSearchParams();
  const contextQuery = new URLSearchParams(); if (params.get("fund")) contextQuery.set("fund", params.get("fund")!); if (params.get("portfolio_snapshot")) contextQuery.set("snapshot_id", params.get("portfolio_snapshot")!);
  const fundQuery = contextQuery.size ? `?${contextQuery}` : "";
  const { audience } = useApp();
  const { data, error } = useApi<PositionT>(`/intel/book/${encodeURIComponent(ticker)}${fundQuery}`);
  if (!data) return <Loading error={error} />;
  const insights = arr<Card>(data.insights);
  return (
    <div>
      <PageHead title={<span>{data.name ?? data.ticker ?? ticker}</span>}
        sub={<>{data.held ? <>held · weight {pct(data.weight, 1)}</> : data.holding_status === "not_disclosed" ? "not disclosed in the selected snapshot" : data.holding_status === "not_reconciled" ? "holdings not reconciled" : "not held"} · <Link to={`/intel/book${params.toString() ? `?${params}` : ""}`}>← Portfolio</Link></>} />
      {data.instrument_id && <ResearchAction selection={{ origin_type: params.get("fund") && data.snapshot_id && data.held ? "portfolio_position" : "record", origin_id: data.instrument_id, fund_id: params.get("fund"), snapshot_id: data.snapshot_id }} />}
      {data.holdings_as_of && <p className="small">{data.holding_status === "not_disclosed" ? "Selected disclosure as of" : "Holding as of"} {data.holdings_as_of}. {data.source_url ? <a href={data.source_url} target="_blank" rel="noreferrer">Holding source ↗</a> : data.source}</p>}
      {data.sample_holdings && <p className="small"><span className="badge warn">Sample holdings</span> These position weights are fictional development inputs.</p>}
      {data.research_identity_warning && <p className="banner warn" role="status">{data.research_identity_warning}</p>}
      {!data.research_identity_warning && (data.no_lab_signal || insights.length === 0) && (
        <div className="banner info" role="status">ℹ No related insights on {data.ticker ?? ticker} in the last 30 days.</div>
      )}
      <ResourceManager resource="holdings" label="holding" selectedId={data.ticker ?? ticker} />
      {data.instrument_id && <FinancialMetrics entityId={data.instrument_id} fundId={params.get("fund") ?? undefined} />}
      {data.instrument_id && <ValuationPanel instrumentId={data.instrument_id} fundId={params.get("fund") ?? undefined} />}
      {data.instrument_id && <InvestmentReviewWorkspace kind="decision" instrumentId={data.instrument_id} fundId={params.get("fund") ?? undefined} />}
      <div className="two-col">
        <div style={{ minWidth: 0 }}>
          <Section title={`Insight timeline (${insights.length})`}>
            {insights.length === 0 ? <Empty>No insights.</Empty> :
              insights.map((c) => <InsightCard key={c.id} card={c} audience={audience} actions={false} />)}
          </Section>
        </div>
        <div style={{ minWidth: 0 }}>
          <Section title="How this instrument is connected">
            <ExposureGraph paths={arr<ExposurePathT | string>(data.exposure)} ticker={data.ticker ?? ticker} />
            {arr<ExposurePathT | string>(data.exposure).map((p, k) => <ExposurePath key={k} p={p} />)}
          </Section>
          <Section title="Related research arguments">
            {arr(data.theses).length === 0 ? <div className="small muted">Not linked to a thesis.</div> : (
              <div className="chips">{arr(data.theses).map((t, k) => typeof t === "string"
                ? <Link key={k} className="chip" to={`/intel/theses/${encodeURIComponent(shortId(t))}`}>{shortId(t)}</Link>
                : <PillarChip key={k} {...(obj(t) as { thesis?: string })} />)}</div>
            )}
          </Section>
          <Section title="Open questions">
            <WatchHistoryNotice count={data.watch_history_unavailable} />
            {arr(data.cruxes).length === 0 ? <div className="small muted">{data.watch_history_unavailable ? "No recorded open questions." : "No open questions."}</div> :
              arr(data.cruxes).map((c, k) => {
                const o = typeof c === "string" ? { text: c } : obj(c);
                return <CruxRow key={k} text={str(o.text)} status={o.status as string | undefined} due={o.due_at as string | undefined} />;
              })}
          </Section>
          <Section title="Settled forecasts">
            {arr(data.settled).length === 0 ? <div className="small muted">No forecasts on this ticker have settled yet.</div> : (
              <table>
                <thead><tr><th>Call</th><th>Source</th><th>Outcome</th></tr></thead>
                <tbody>{arr<NonNullable<PositionT["settled"]>[number]>(data.settled).map((s, k) => {
                  const o = outcome(s.outcome);
                  const d = dirOf(s.direction);
                  return (
                    <tr key={k}>
                      <td>{ARROW[d]} {s.horizon_days ?? "?"}d {s.insight_id && <Link to={`/intel/insight/${encodeURIComponent(s.insight_id)}`} className="small">open</Link>}</td>
                      <td>{s.source ?? "–"}</td>
                      <td><span className={`badge ${o.cls}`}>{o.label}</span></td>
                    </tr>
                  );
                })}</tbody>
              </table>
            )}
            <div className="small muted" style={{ marginTop: 6 }}>Bull, bear and judge calls are frozen at decision time and settled by code.</div>
          </Section>
        </div>
      </div>
    </div>
  );
}
