import { ResearchAction } from "../../components/intel/ResearchAction";
import { ThesisValuations } from "../../components/investments/ValuationOverview";
import { ResourceManager } from "../../components/ResourceManager";
import { InvestmentReviewWorkspace } from "../../components/investments/InvestmentReviewWorkspace";
import { Link, useParams } from "react-router";
import type { Card } from "../../api";
import { InsightCard } from "../../components/intel/InsightCard";
import { Empty, Loading, PageHead, Section } from "../../components/ui";
import { useApp } from "../../context";
import { ARROW, arr, day, dirOf, obj, shortId, str } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { AssumptionFundFilter, AssumptionReviewPanel } from "../../components/investments/AssumptionReviewPanel";
import { Score, type ThesisT } from "./Theses";

interface ThesisDetail extends Omit<ThesisT, "pillars"> {
  pillars?: { id?: string; text?: string; falsifier?: string; insights?: unknown[]; risks?: unknown }[];
  disconfirming?: Card[]; supporting?: Card[];
  unresolved_evidence?: Card[];
  update_log?: { at?: string; insight_id?: string; impact?: string; pillar?: string; text?: string }[];
  review?: unknown; debates?: unknown[]; risks?: unknown[];
}

export default function Thesis() {
  const { id = "" } = useParams();
  const { audience, configuration } = useApp();
  const [fund] = useQueryParam("fund");
  const portfolio = configuration?.navigation.some(view => view.capability === "portfolio");
  const selectedFund = portfolio ? fund : "";
  const { data, error } = useApi<ThesisDetail>(`/intel/theses/${encodeURIComponent(id)}${selectedFund ? `?fund=${encodeURIComponent(selectedFund)}` : ""}`);
  if (!data) return <Loading error={error} />;
  const review = obj(data.review);
  return (
    <div>
      <PageHead title={data.title ?? id} sub={<>
        <span className="mono">{shortId(data.id ?? id)}</span>{data.stance && ` · ${data.stance}`}{data.conviction && ` · conviction ${data.conviction}`}
        {" · "}<Link to={`/intel/theses${selectedFund ? `?fund=${encodeURIComponent(selectedFund)}` : ""}`}>← all theses</Link></>}
        right={<div className="row" style={{ gap: 14 }}><Score s={data.score_4w} label="4w" /><Score s={data.score_12w} label="12w" /></div>} />
      <ResearchAction selection={{ origin_type: "thesis", origin_id: data.id ?? `thesis:${id}`, fund_id: selectedFund || undefined }} />
      <ResourceManager resource="theses" label="thesis" selectedId={id} />
      {portfolio && <AssumptionFundFilter />}
      {data.investment_review && <AssumptionReviewPanel review={data.investment_review} />}
      {portfolio && <ThesisValuations key={`${selectedFund}:${data.id ?? id}`} fundId={selectedFund} thesisId={data.id ?? `thesis:${id}`} />}
      <div className="two-col">
        <div style={{ minWidth: 0 }}>
          <Section title={`Findings with declared thesis challenges (${arr(data.disconfirming).length})`}>
            {arr(data.disconfirming).length === 0 ? <div className="small muted">No finding-level thesis challenges recorded in this window. Fund-specific assumption assessments appear above.</div> :
              arr<Card>(data.disconfirming).map((c) => <InsightCard key={c.id} card={c} audience={audience} actions={false} />)}
          </Section>
          <div id="structured-assumptions"><InvestmentReviewWorkspace key={selectedFund || "all"} kind="assumption" thesisId={data.id ?? `thesis:${id}`} fundId={selectedFund || undefined} /></div>
          <Section title="Supporting arguments">
            {arr<NonNullable<ThesisDetail["pillars"]>[number]>(data.pillars).map((p, k) => (
              <div key={p.id ?? k} style={{ marginBottom: 12 }}>
                <div><b className="mono">{shortId(p.id ?? String(k + 1))}</b> {p.text}</div>
                {p.falsifier && <div className="small muted">Would be disproved by: {p.falsifier}</div>}
                {arr(p.insights).length > 0 && (
                  <ul className="small" style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                    {arr(p.insights).map((x, j) => {
                      const o = obj(x);
                      const d = dirOf(o.impact);
                      return <li key={j}>{ARROW[d]} <Link to={`/intel/insight/${encodeURIComponent(str(o.id ?? o.insight_id))}`}>{str(o.claim ?? o.id)}</Link> <span className="muted">{day(o.at ?? o.available_at)}</span></li>;
                    })}
                  </ul>
                )}
              </div>
            ))}
          </Section>
          <Section title={`Supporting evidence (${arr(data.supporting).length})`}>
            {arr(data.supporting).length === 0 ? <Empty>No supporting insights in the window.</Empty> :
              arr<Card>(data.supporting).map((c) => <InsightCard key={c.id} card={c} variant="compact" />)}
          </Section>
          {arr(data.unresolved_evidence).length > 0 && <Section title="Neutral or unclassified evidence">{arr<Card>(data.unresolved_evidence).map(card => <InsightCard key={card.id} card={card} variant="compact" />)}</Section>}
        </div>
        <div style={{ minWidth: 0 }}>
          <Section title="Evidence updates">
            {arr(data.update_log).length === 0 ? <div className="small muted">No updates.</div> : (
              <ul className="timeline">
                {arr<NonNullable<ThesisDetail["update_log"]>[number]>(data.update_log).map((u, k) => {
                  const d = dirOf(u.impact);
                  return (
                    <li key={k}><span className="num muted">{day(u.at)}</span> · <b style={{ color: d === "up" ? "var(--agent)" : d === "down" ? "var(--bear)" : undefined }}>{ARROW[d]} {u.impact}</b>
                      {u.pillar && <span className="mono"> {shortId(u.pillar)}</span>} — {u.text}
                      {u.insight_id && <> <Link to={`/intel/insight/${encodeURIComponent(u.insight_id)}`}>open</Link></>}</li>
                  );
                })}
              </ul>
            )}
          </Section>
          {arr(data.risks).length > 0 && <Section title="Invalidating risks"><ul className="small" style={{ margin: 0, paddingLeft: 18 }}>{arr(data.risks).map((r, k) => <li key={k}>{str(r)}</li>)}</ul></Section>}
          <Section title="Weekly review">
            {data.review ? (
              review.id ? <Link to={`/intel/reports/${encodeURIComponent(str(review.id))}`}>{str(review.title ?? "Open review")} · {day(review.at)}</Link> : <div className="small">{str(data.review)}</div>
            ) : <div className="small muted">No review yet.</div>}
          </Section>
          <Section title="Opposing analyses">
            {arr(data.debates).length === 0 ? <div className="small muted">No debates on weakened pillars.</div> : (
              <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
                {arr(data.debates).map((x, k) => {
                  const o = obj(x);
                  const j = obj(o.judge);
                  return <li key={k}><Link to={`/intel/insight/${encodeURIComponent(str(o.insight_id))}`}>{str(o.claim ?? o.insight_id ?? o.id)}</Link> · lean <b>{str(j.lean ?? o.lean ?? "–")}</b>{o.shadow ? <span className="badge" style={{ marginLeft: 4 }}>shadow</span> : null}</li>;
                })}
              </ul>
            )}
          </Section>
        </div>
      </div>
    </div>
  );
}
