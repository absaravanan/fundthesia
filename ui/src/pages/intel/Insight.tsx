import { isSample, readableName } from "../../product";
import { useState } from "react";
import { api, friendly } from "../../api";
import { PublishInsight } from "../../components/intel/PublishInsight";
import { Button } from "../../components/ui/button";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import type { Debate, Evidence, ExposurePathT, FollowUpT, Forecast, ThesisImpact } from "../../api";
import { CitationChip, CitedText } from "../../components/intel/CitationChip";
import { CruxRow } from "../../components/intel/CruxRow";
import { WatchHistoryNotice } from "../../components/intel/WatchHistoryNotice";
import { DebatePanel } from "../../components/intel/DebatePanel";
import { ExposurePath } from "../../components/intel/ExposurePath";
import { FeedbackBar } from "../../components/intel/FeedbackBar";
import { ForecastBlock } from "../../components/intel/ForecastBlock";
import { ForecastContext } from "../../components/investments/ForecastContext";
import { HowToTry } from "../../components/intel/InsightCard";
import { PillarChip } from "../../components/intel/PillarChip";
import { InsightBadge, TierBadge } from "../../components/intel/TierBadge";
import { TickerChip } from "../../components/intel/TickerChip";
import { WhyFlagged, type WhyFlaggedT } from "../../components/intel/WhyFlagged";
import { Copy, Kv, Loading, Section } from "../../components/ui";
import { useApp } from "../../context";
import { entityHref, audienceInfo } from "../../workspace";
import { shareUrl } from "../../sharedView";
import { ago, arr, day, dt, num, obj, str } from "../../format";
import { useApi } from "../../hooks";
import { FundRelevancePanel } from "../../components/investments/FundRelevancePanel";

interface Citation { text?: string; ev?: string[] | string; status?: string; reason?: string }
interface Detail {
  insight: Record<string, unknown> & {
    id: string; claim?: string; tier?: string; type?: string; status?: string; field_status?: Record<string, string>;
    citations?: Citation[]; evidence_ids?: string[]; exposure_paths?: ExposurePathT[]; thesis_impacts?: ThesisImpact[];
    forecast?: Forecast | null; falsifier?: string; swing_factor?: string; audience_takes?: Record<string, Record<string, unknown>>;
    data_limitations?: unknown; coverage_gaps?: unknown; score_version?: string; revision?: number; change_kind?: string;
    available_at?: string; entities?: string[]; time_sensitivity?: string; badges?: string[];
  };
  why_flagged?: WhyFlaggedT | null; evidence?: Evidence[];
  replay_evidence_withheld?: number;
  revisions?: { id: string; revision?: number; change_kind?: string; claim?: string; at?: string }[];
  timeline?: { first_seen?: string | null; sources?: number; items?: { item_id: string; title?: string; url?: string; kind?: string; at?: string }[]; markers?: { run?: string; marker?: string; rank?: number; at?: string }[] };
  watch_history_unavailable?: number;
  followups?: FollowUpT[]; related?: { id: string; claim?: string; tier?: string; why?: string; at?: string }[];
  analogues?: Record<string, unknown>[]; experiment_card?: unknown; debate?: Debate | null;
}

const LABELS: Record<string, string> = {
  summary: "What it means", impact: "Impact", suggested_step: "Suggested step", step: "Suggested step", action: "Suggested step",
  adopt: "Verdict", how_to_try: "How to try", effort: "Effort", licence: "Licence", license: "Licence", cost: "Cost",
  benchmarks: "Benchmarks", questions: "Questions to ask", risks: "Risks", time_sensitivity: "Time sensitivity",
};

function Take({ take }: { take?: Record<string, unknown> | null }) {
  const t = obj(take);
  const entries = Object.entries(t).filter(([, v]) => v != null && v !== "");
  if (!entries.length) return <div className="small muted">No take for this audience.</div>;
  return (
    <div className="stack">
      {entries.map(([k, v]) => {
        if (k === "how_to_try") return <HowToTry key={k} value={v} />;
        const label = LABELS[k] ?? k.replace(/_/g, " ");
        if (Array.isArray(v)) return <div key={k}><span className="label">{label}</span><ul className="small" style={{ margin: 0, paddingLeft: 18 }}>{v.map((x, i) => <li key={i}><CitedText text={str(x)} /></li>)}</ul></div>;
        if (typeof v === "object") return <div key={k}><span className="label">{label}</span> <span className="small mono">{Object.entries(obj(v)).map(([a, b]) => `${a} ${str(b)}`).join(" · ")}</span></div>;
        if (k === "adopt") return <div key={k}><span className="label">{label}</span> <span className={`verdict ${str(v).toUpperCase()}`}>{str(v).toUpperCase()}</span></div>;
        return <div key={k}><span className="label">{label}</span> <CitedText text={str(v)} /></div>;
      })}
    </div>
  );
}

function List({ v }: { v: unknown }) {
  const a = Array.isArray(v) ? v : v ? [v] : [];
  if (!a.length) return <span className="muted small">none recorded</span>;
  return <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>{a.map((x, i) => <li key={i}><CitedText text={typeof x === "string" ? x : str(obj(x).text ?? obj(x).gap ?? x)} /></li>)}</ul>;
}

function Caveat({ fs, k }: { fs: Record<string, string>; k: string | string[] }) {
  const keys = Array.isArray(k) ? k : [k];
  const st = keys.map((x) => fs[x]).find((x) => x && x !== "verified" && x !== "ok");
  if (!st) return null;
  return <span className={`badge ${st === "blocked" ? "bad" : "warn"}`} title={`field status: ${st}`}>! {st}</span>;
}

export default function Insight() {
  const { id = "" } = useParams();
  return <InsightDetail key={id} />;
}

function InsightDetail() {
  const location = useLocation();
  const navigate = useNavigate();
  const from = typeof location.state?.from === "string" && /^\/(?!\/)/.test(location.state.from) ? location.state.from : "/intel";
  const { id = "" } = useParams();
  const { audience, asOf, me, readOnly, isOperator, configuration } = useApp();
  const lens = audienceInfo(configuration, audience);
  const [correcting, setCorrecting] = useState(false);
  const [retracting, setRetracting] = useState(false);
  const [reason, setReason] = useState("");
  const [actionError, setActionError] = useState("");
  const [pending, setPending] = useState(false);
  const { data, error, reload } = useApi<Detail>(`/intel/insights/${encodeURIComponent(id)}`);
  if (!data) return <Loading error={error} />;
  const i = data.insight ?? ({ id } as Detail["insight"]);
  const fs = obj(i.field_status) as Record<string, string>;
  const status = str(i.status);
  const caveated = status === "caveated" || Object.values(fs).includes("caveated");
  const abstained = status === "abstained";
  const takes = obj(i.audience_takes);
  const take = obj(takes[audience]);
  const deb = data.debate ?? null;
  const judge = deb?.judge ?? null;
  const cruxes = arr(judge?.cruxes).map((c) => (typeof c === "string" ? c : str(obj(c).text ?? c)));
  const citations = arr<Citation>(i.citations);
  const publisher = obj(i.published_by);
  const newerRevision = data.revisions?.filter((r) => (r.revision ?? 0) > (i.revision ?? 1)).sort((a, b) => (b.revision ?? 0) - (a.revision ?? 0))[0];
  const currentRevision = !newerRevision;
  const canCorrect = !asOf && currentRevision && !readOnly && ["analyst", "operator", "admin"].includes(me?.role ?? "") && status !== "retracted";
  const canRetract = canCorrect && (isOperator || publisher.user_id === me?.user_id);
  const tl = data.timeline ?? {};
  const badges = arr<string>(i.badges);
  if (caveated && !badges.includes("CAVEATED")) badges.push("CAVEATED");
  if (judge?.contested && !badges.includes("CONTESTED")) badges.push("CONTESTED");

  return (
    <div className="stack" style={{ gap: 12 }}>
      {correcting && <PublishInsight onClose={() => setCorrecting(false)} onChange={reload} initialClaim={i.claim ?? ""} initialSummary={str(take.summary ?? "")} initialType={i.type ?? "research"} initialEntities={i.entities ?? []} evidenceIds={i.evidence_ids ?? []} supersedesId={i.id} expectedRevision={i.revision ?? 1} />}
      {actionError && <p role="alert" className="error-box">{actionError}</p>}
      {newerRevision && <div role="status" className="banner">You are viewing an earlier revision. Revision {newerRevision.revision}{newerRevision.change_kind ? ` (${newerRevision.change_kind})` : ""} is available. <Link to={`/intel/insight/${encodeURIComponent(newerRevision.id)}`}>View latest revision →</Link></div>}
      {retracting && canRetract && <form className="panel stack gap-3" onSubmit={async (e) => {
        e.preventDefault(); setPending(true); setActionError("");
        try { const result = await api.post<{ insight_id: string }>(`/intel/insights/${encodeURIComponent(i.id)}/retract`, { expected_revision: i.revision ?? 1, reason }); setRetracting(false); navigate(`/intel/insight/${encodeURIComponent(result.insight_id)}`); }
        catch (err) { setActionError(friendly(err)); } finally { setPending(false); }
      }}><h2>Retract shared insight</h2><p className="small muted">This publishes a retraction and reason to the workspace. Earlier revisions remain in the history.</p><label>Public reason<textarea required minLength={10} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} disabled={pending} /></label><Button type="submit" disabled={pending || reason.trim().length < 10}>Publish retraction</Button></form>}
      <header className={`detail-head panel ${caveated ? "card st-caveated" : ""} ${abstained ? "abstained" : ""}`} style={{ marginBottom: 0 }}>
        <div className="row between small">
          <nav className="row small muted" aria-label="Breadcrumb"><Link to={from}>{/^\/intel(?:\?|$)/.test(from) ? "Overview" : "Back"}</Link> › <span>{i.type ?? "insight"}</span> › <span className="mono">{i.id}</span></nav>
          <div className="row insight-header-actions">{canCorrect && <Button variant="outline" onClick={() => setCorrecting(true)}>Propose correction</Button>}{canRetract && <Button variant="ghost" onClick={() => setRetracting(!retracting)}>Retract insight</Button>}<Copy text={typeof window !== "undefined" ? shareUrl(window.location.href, asOf, audience) : ""} label="share link" /></div>
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <TierBadge tier={i.tier} />
          {isSample(i) && <span className="badge warn">Sample data</span>}
          <span className={`badge ${status === "verified" || status === "published" ? "ok" : status === "caveated" ? "warn" : status === "blocked" ? "bad" : ""}`}>{status === "verified" || status === "published" ? "✓" : status === "caveated" ? "!" : "·"} {status === "verified" ? "Claim checked against cited sources" : status === "published" ? "Shared with workspace" : status === "caveated" ? "Some claims unverified" : status || "Verification status unavailable"}</span>
          {badges.map((b) => <InsightBadge key={b} b={b} />)}
          <span className="small muted">available {dt(i.available_at)} ({ago(i.available_at, asOf ? new Date(asOf) : undefined)})</span>
          {asOf && <span className="badge" style={{ color: "var(--replay)", borderColor: "var(--replay)" }}>as of {dt(asOf)}</span>}
          {i.revision != null && <span className="small muted">rev {i.revision}{i.change_kind ? ` · ${i.change_kind}` : ""}</span>}
          <span className="small muted">score <code>{i.score_version ?? data.why_flagged?.score_version ?? "–"}</code></span>
        </div>
        <h1 className="claim-lg">{i.claim ?? "(no claim)"}</h1>
        {str(i.namespace).startsWith("replay:") && <p className="small muted"><InsightBadge b="HISTORICAL" /> This finding was produced in a historical run; it does not establish when the system first detected the event.</p>}
        {asOf && Boolean(data.replay_evidence_withheld) && <p className="small muted" role="status">Some cited evidence is unavailable at this replay time.</p>}
        <div className="chips">
          {arr<string>(i.entities).map((e) => { const href = entityHref(configuration, { id: e }); return href ? <Link key={e} className="chip ent" to={href}>{readableName(e)}</Link> : <span key={e} className="chip ent">{readableName(e)}</span>; })}
          {arr<ExposurePathT>(i.exposure_paths).map((x, k) => <TickerChip key={`t${k}`} ticker={x.ticker} direction={x.direction} held={x.held} weight={x.fund_weight} />)}
          {arr<ThesisImpact>(i.thesis_impacts).map((t, k) => <PillarChip key={`p${k}`} {...t} />)}
          {i.time_sensitivity && <span className="badge">⏱ {str(i.time_sensitivity)}</span>}
        </div>
        {caveated && Object.keys(fs).length > 0 && (
          <div className="small" style={{ color: "var(--ai)" }}>! Caveated fields: {Object.entries(fs).filter(([, v]) => v !== "verified" && v !== "ok").map(([k, v]) => `${k} (${v})`).join(", ")}</div>
        )}
        {abstained && (
          <div className="small">Extraction abstained. Missing: {Object.entries(fs).filter(([, v]) => v === "abstained" || v === "missing").map(([k]) => k).join(", ") || "see data limits below"}.</div>
        )}
      </header>
      {lens.presentation === "investment" && <FundRelevancePanel findingId={i.id} entities={i.entities ?? []} claim={i.claim ?? ""} />}

      <div className="two-col">
        <div style={{ minWidth: 0 }}>
          <div id="evidence" /><Section title="What happened" right={<Caveat fs={fs} k={["claim", "citations"]} />}>
            {citations.length === 0 ? (
              <div className="small"><CitedText text={i.claim} /> {arr<string>(i.evidence_ids).map((e) => <CitationChip key={e} ev={e} />)}</div>
            ) : (
              <ul style={{ margin: 0, paddingLeft: 18 }}>
                {citations.map((c, k) => {
                  const evs = Array.isArray(c.ev) ? c.ev : c.ev ? [c.ev] : [];
                  const bad = c.status && !["verified", "ok", "supported"].includes(c.status);
                  return (
                    <li key={k} style={{ marginBottom: 6 }}>
                      <span className={c.status === "struck" ? "struck" : ""}><CitedText text={c.text} /></span> {evs.map((e) => <CitationChip key={e} ev={e} />)}
                      {bad && <span className={`badge ${c.status === "struck" || c.status === "unsupported" ? "bad" : "warn"}`} style={{ marginLeft: 4 }}>{c.status}{c.reason ? `: ${c.reason}` : ""}</span>}
                    </li>
                  );
                })}
              </ul>
            )}
          </Section>
          <Section title={`What it means · ${lens.name}`} right={<Caveat fs={fs} k={["audience_takes", "take"]} />}>
            <Take take={take} />
          </Section>
          {(i.forecast || lens.presentation === "investment") && <Section title="Forecast" right={<Caveat fs={fs} k="forecast" />}>
            <ForecastBlock f={i.forecast} lean={judge?.lean} p={judge?.p} />
            <ForecastContext findingId={i.id} />
          </Section>}
          <Section title="What would disprove this?" right={<Caveat fs={fs} k="falsifier" />}>
            {i.falsifier ? <div className="small"><CitedText text={i.falsifier} /></div> : <div className="small muted">No falsifier recorded.</div>}
            {i.swing_factor && <div className="small" style={{ marginTop: 6 }}><span className="label">swing factor</span> <CitedText text={i.swing_factor} /></div>}
          </Section>
          {deb && <DebatePanel debate={deb} insightId={i.id} followups={data.followups} onChange={reload} />}
          {(arr(i.exposure_paths).length > 0 || arr(i.thesis_impacts).length > 0 || lens.presentation === "investment") && <Section title="Finding’s declared exposure paths" right={<Caveat fs={fs} k="exposure_paths" />}>
            {arr(i.exposure_paths).length === 0 ? <div className="small muted">No exposure paths recorded on this finding. Fund-specific economic relationships appear in the fund relevance section.</div> :
              arr<ExposurePathT>(i.exposure_paths).map((p, k) => <ExposurePath key={k} p={p} />)}
            {arr<ThesisImpact>(i.thesis_impacts).length > 0 && (
              <ul className="small" style={{ margin: "8px 0 0", paddingLeft: 18 }}>
                {arr<ThesisImpact>(i.thesis_impacts).map((t, k) => <li key={k}><PillarChip {...t} /> {t.why}</li>)}
              </ul>
            )}
          </Section>}
          <div className="cols-2">
            <Section title="Data limits"><List v={i.data_limitations} /></Section>
            <Section title="Coverage gaps"><List v={i.coverage_gaps} /></Section>
          </div>
          <Section title={`Sources (${arr(data.evidence).length})`}>
            {arr<Evidence>(data.evidence).length === 0 ? <div className="small muted">No evidence available as of this time.</div> : (
              <ul className="small" style={{ margin: 0, paddingLeft: 0, listStyle: "none" }}>
                {arr<Evidence>(data.evidence).map((e) => (
                  <li key={e.id} style={{ marginBottom: 4 }}><CitationChip ev={e.id} /> <span className="badge">{e.kind}</span>{" "}
                    {typeof e.value === "string" ? `“${e.value.slice(0, 140)}${e.value.length > 140 ? "…" : ""}”` : str(e.value).slice(0, 100)}
                    <span className="muted"> · {day(e.published_at)}{e.producer ? ` · ${e.producer}` : ""}</span></li>
                ))}
              </ul>
            )}
          </Section>
        </div>

        <div style={{ minWidth: 0 }}>
          <Section title="Processing details"><WhyFlagged wf={data.why_flagged} /></Section>
          <Section title="Story timeline">
            <div className="small muted" style={{ marginBottom: 6 }}>first seen {dt(tl.first_seen)} · {tl.sources ?? arr(tl.items).length} sources</div>
            <ul className="timeline">
              {arr<NonNullable<NonNullable<Detail["timeline"]>["items"]>[number]>(tl.items).map((it) => (
                <li key={it.item_id}><span className="num muted">{dt(it.at)}</span> · <span className="badge">{it.kind}</span>{" "}
                  {it.url ? <a href={it.url} target="_blank" rel="noreferrer">{it.title || it.url}</a> : it.title}</li>
              ))}
              {arr<NonNullable<NonNullable<Detail["timeline"]>["markers"]>[number]>(tl.markers).map((m, k) => (
                <li key={`m${k}`} className="muted"><span className="num">{dt(m.at)}</span> · marker <b>{m.marker ?? "–"}</b>{m.rank != null ? ` · rank ${m.rank}` : ""}</li>
              ))}
            </ul>
          </Section>
          {arr(data.revisions).length > 1 && (
            <Section title="Revisions">
              <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
                {arr<NonNullable<Detail["revisions"]>[number]>(data.revisions).map((r) => (
                  <li key={r.id}>{r.id === i.id ? <b>rev {r.revision}</b> : <Link to={`/intel/insight/${encodeURIComponent(r.id)}`}>rev {r.revision}</Link>} · {r.change_kind} · {day(r.at)}</li>
                ))}
              </ul>
            </Section>
          )}
          <Section title="Follow-ups" right={<Link to="/intel/watch" className="small">Monitoring →</Link>}>
            <WatchHistoryNotice count={data.watch_history_unavailable} />
            {arr(data.followups).length === 0 ? <div className="small muted">{data.watch_history_unavailable ? "No recorded follow-ups at this time." : "None."}</div> :
              arr<FollowUpT>(data.followups).map((f) => <CruxRow key={f.id} text={`${f.kind ? `[${f.kind}] ` : ""}${f.text ?? ""}`} status={f.status} due={f.due_at} />)}
          </Section>
          <Section title="Related">
            {arr(data.related).length === 0 ? <div className="small muted">Nothing related.</div> : (
              <ul className="small" style={{ margin: 0, paddingLeft: 0, listStyle: "none" }}>
                {arr<NonNullable<Detail["related"]>[number]>(data.related).map((r) => (
                  <li key={r.id} style={{ marginBottom: 6 }}><TierBadge tier={r.tier} /> <Link to={`/intel/insight/${encodeURIComponent(r.id)}`}>{r.claim}</Link> <span className="muted">· same {r.why} · {day(r.at)}</span></li>
                ))}
              </ul>
            )}
          </Section>
          {arr(data.analogues).length > 0 && (
            <Section title="Similar past developments">
              <ul className="small" style={{ margin: 0, paddingLeft: 0, listStyle: "none" }}>
                {arr<Record<string, unknown>>(data.analogues).map((a, k) => {
                  const rest = Object.entries(a).filter(([x, v]) => !["insight_id", "claim", "at", "tier"].includes(x) && v != null && typeof v !== "object");
                  return (
                    <li key={k} style={{ marginBottom: 6 }}>
                      <TierBadge tier={str(a.tier)} /> <Link to={`/intel/insight/${encodeURIComponent(str(a.insight_id))}`}>{str(a.claim)}</Link> <span className="muted">· {day(a.at)}</span>
                      {rest.length > 0 && <div className="mono muted">{rest.map(([x, v]) => `${x} ${typeof v === "number" ? num(v, 3) : str(v)}`).join(" · ")}</div>}
                    </li>
                  );
                })}
              </ul>
            </Section>
          )}
          {data.experiment_card != null && (
            <Section title="Trial plan">
              {typeof data.experiment_card === "string" ? <div className="small">{data.experiment_card}</div> : (
                <Kv entries={Object.entries(obj(data.experiment_card)).map(([k, v]) => [k, k === "how_to_try" || k === "snippet" ? <HowToTry value={v} /> : typeof v === "object" ? str(v) : str(v)])} />
              )}
            </Section>
          )}
        </div>
      </div>
      <FeedbackBar insightId={i.id} audience={audience} type={i.type} entities={arr<string>(i.entities)} claim={i.claim} cruxes={cruxes} sticky />
    </div>
  );
}
