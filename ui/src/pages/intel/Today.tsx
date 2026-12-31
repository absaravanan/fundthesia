import { OverviewGuide, TrendsPreview, FirstInvestigationGuide } from "../../components/intel/OverviewGuide";
import { SelectField, SelectOption } from "../../components/SelectField";
import { ResearchReviewQueue } from "../../components/investments/ResearchReviewQueue";
import type { MonitoringReferences } from "../../components/investments/monitorTypes";
import { PublishInsight } from "../../components/intel/PublishInsight";
import { readableName, isSample } from "../../product";
import { viewLabel } from "../../workspace";
import { ConsoleLink } from "../../components/ConsoleLink";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api, type Card, type Feed } from "../../api";
import { createWatch, sendFeedback } from "../../components/intel/actions";
import { useDeepDive } from "../../components/intel/FeedbackBar";
import { InsightCard } from "../../components/intel/InsightCard";
import { NothingMaterial } from "../../components/intel/NothingMaterial";
import { StatusBanners } from "../../components/intel/StatusBanner";
import { TierBadge } from "../../components/intel/TierBadge";
import { TickerChip } from "../../components/intel/TickerChip";
import { WatchHistoryNotice } from "../../components/intel/WatchHistoryNotice";
import { Empty, Loading } from "../../components/ui";
import { useApp } from "../../context";
import { audienceInfo } from "../../workspace";
import { arr, day, dt, num, obj, str, usd } from "../../format";
import { useAction, useApi, useHotkeys, useInterval, useQueryParam } from "../../hooks";

type PagedFeed = Feed & { total?: number; offset?: number; limit?: number; has_more?: boolean; next_offset?: number | null };

const TIERS = ["critical", "high", "medium", "low"];

interface Rail {
  watch_history_unavailable?: number;
  watching?: { id: string; kind?: string; text?: string; status?: string; due_at?: string | null }[];
  catalysts?: { id: string; text?: string; due_at?: string | null }[];
  book_moves?: { ticker: string; weight?: number | string | null; up?: number; down?: number; unknown?: number; neutral?: number; mixed?: number }[];
  fund_coverage?: unknown;
  health?: { sources?: number; stale?: string[]; stale_detail?: { name: string; connection_id: string; reason: string }[]; ok?: boolean };
}

function TopCall({ v }: { v: unknown }) {
  if (!v) return null;
  if (typeof v === "string") return <span>{v}</span>;
  const o = obj(v);
  const tickers = arr(o.tickers).map((t) => (typeof t === "string" ? { ticker: t } : obj(t)));
  return (
    <span className="row" style={{ gap: 6 }}>
      <span>{str(o.text ?? o.claim ?? o.one_sentence ?? o.title ?? "")}</span>
      {tickers.map((t, i) => <TickerChip key={i} ticker={str(t.ticker)} direction={t.direction as string | undefined} held={Boolean(t.held)} />)}
      {o.lean != null && <span className="small">lean <b>{str(o.lean)}</b></span>}
      {o.insight_id != null && <Link to={`/intel/insight/${encodeURIComponent(str(o.insight_id))}`} className="small">open →</Link>}
    </span>
  );
}

function Funnel({ steps }: { steps?: Feed["funnel"] }) {
  if (!steps?.length) return null;
  return (
    <nav className="funnel" aria-label="Noise funnel">
      {steps.map((s, i) => {
        const dropped = (s.dropped ?? 0) + (s.abstained ?? 0);
        return (
          <span key={s.step} className="row" style={{ gap: 4 }}>
            {i > 0 && <span className="arrow" aria-hidden>›</span>}
            <Link to={`/intel/filtered?step=${encodeURIComponent(s.step)}`} title={`See what ${s.step} filtered`}>
              <span className="label">{s.step}</span>
              <span className="num">{num(s.done ?? s.total ?? 0)}{s.total != null && s.done != null && s.total !== s.done ? ` / ${num(s.total)}` : ""}</span>
              {dropped > 0 && <span className="small muted">−{num(dropped)} dropped</span>}
              {s.cost_usd ? <span className="small muted">{usd(s.cost_usd)}</span> : null}
            </Link>
          </span>
        );
      })}
    </nav>
  );
}

function RightRail({ audience, fundId }: { audience: string; fundId?: string }) {
  const { configuration } = useApp();
  const lens = audienceInfo(configuration, audience);
  const enabled = (capability: string) => !configuration || configuration.navigation.some(view => view.capability === capability);
  const { data, error } = useApi<Rail>(`/intel/rail?audience=${audience}${fundId ? `&fund=${encodeURIComponent(fundId)}` : ""}`);
  if (!data) return <aside className="rail"><Loading error={error} /></aside>;
  const h = data.health ?? {};
  return (
    <aside className="rail" aria-label="Right rail"><div className="rail-heading">Workspace pulse</div>
      {configuration?.navigation.some(view => view.capability === "portfolio") && <ResearchReviewQueue key={fundId ?? "all"} fundId={fundId} compact />}
      {enabled("watch") && <section className="panel">
        <div className="row between"><h3 className="label">Monitoring ({arr(data.watching).length})</h3><Link to="/intel/watch" className="small">all →</Link></div>
        <WatchHistoryNotice count={data.watch_history_unavailable} />
        {arr(data.watching).length === 0 ? <div className="small muted">{data.watch_history_unavailable ? "No recorded active monitors." : "No active monitors."}</div> : (
          <ul>{arr<NonNullable<Rail["watching"]>[number]>(data.watching).map((w) => (
            <li key={w.id}><span aria-hidden style={{ color: "var(--ai)" }}>◆</span> <Link to={`/intel/watch?watch_id=${encodeURIComponent(w.id)}`}>{w.text}</Link> <span className="muted">· {w.status}{w.due_at ? ` · due ${day(w.due_at)}` : ""}</span></li>
          ))}</ul>
        )}
      </section>}
      {enabled("watch") && <section className="panel">
        <h3 className="label">Follow-ups due this week</h3>
        {arr(data.catalysts).length === 0 ? <div className="small muted">None due.</div> : (
          <ul>{arr<NonNullable<Rail["catalysts"]>[number]>(data.catalysts).map((c) => <li key={c.id}><span className="num muted">{day(c.due_at)}</span> · <Link to={`/intel/watch?watch_id=${encodeURIComponent(c.id)}`}>{c.text}</Link></li>)}</ul>
        )}
      </section>}
      {enabled("portfolio") && lens.presentation === "investment" && (
        <section className="panel">
          <h3 className="label">Findings affecting holdings (7d)</h3>
          {!fundId && <p className="small muted">Findings with a stated direction, plus medium-or-higher findings linked by a relationship.</p>}
          {fundId && <p className="small muted">Selected fund · Up to 100 recent findings · Qualitative directions</p>}
          {arr(data.book_moves).length === 0 ? <div className="small muted">{fundId && !data.fund_coverage ? "No accepted holdings snapshot; fund exposure is unknown." : "No related insights on known held names in this window."}</div> : (
            <ul>{arr<NonNullable<Rail["book_moves"]>[number]>(data.book_moves).map((m) => (
              <li key={m.ticker} className="row"><TickerChip ticker={m.ticker} held weight={m.weight == null ? undefined : Number(m.weight)} />
                <span className="small"><span style={{ color: "var(--agent)" }}>▲{m.up ?? 0}</span> <span style={{ color: "var(--bear)" }}>▼{m.down ?? 0}</span>{m.unknown ? ` · Unknown ${m.unknown}` : ""}{m.neutral ? ` · Neutral ${m.neutral}` : ""}{m.mixed ? ` · Mixed ${m.mixed}` : ""}</span></li>
            ))}</ul>
          )}
        </section>
      )}
      <section className="panel">
        <div className="row between"><h3 className="label">Data health</h3><ConsoleLink to="/admin/ops" className="small">Health</ConsoleLink></div>
        {h.ok === false || arr(h.stale).length ? (
          arr(h.stale_detail).length ? (
            <ul className="small">{arr<NonNullable<NonNullable<Rail["health"]>["stale_detail"]>[number]>(h.stale_detail).map((s) => (
              <li key={s.connection_id}><span aria-hidden style={{ color: "var(--ai)" }}>⚠</span> {s.name} <span className="muted">· {s.reason}</span></li>
            ))}</ul>
          ) : <div className="small" style={{ color: "var(--ai)" }}>⚠ stale: {arr<string>(h.stale).join(", ")}</div>
        ) : <div className="small muted">{h.sources ? `No stale sources recorded (${h.sources} sources)` : "No active source coverage recorded"}</div>}
      </section>
    </aside>
  );
}

const WINDOWS = [1, 3, 7, 14, 30, 90];

/** Critical and high findings older than the window: say so, with the smallest window that shows them all. */
function EarlierPriority({ earlier, days, onWiden }: { earlier: NonNullable<Feed["earlier_priority"]>; days: number; onWiden: (days: number) => void }) {
  const age = (Date.now() - new Date(earlier.oldest_at).getTime()) / 86_400_000;
  const target = WINDOWS.find((w) => w > days && w >= age) ?? 90;
  const parts = [earlier.critical ? `${earlier.critical} critical` : "", earlier.high ? `${earlier.high} high` : ""].filter(Boolean).join(" and ");
  const total = earlier.critical + earlier.high;
  return (
    <div className="banner" role="note">
      {parts} {total === 1 ? "finding is" : "findings are"} older than this window.{" "}
      <button className="btn" onClick={() => onWiden(target)}>Show past {target} days</button>
    </div>
  );
}

export default function Today() {
  const { audience, readOnly: accountReadOnly, asOf, tokenValue, configuration } = useApp();
  const [creatingFinding, setCreatingFinding] = useState(false);
  const lens = audienceInfo(configuration, audience);
  const readOnly = accountReadOnly || Boolean(asOf);
  const act = useAction();
  const nav = useNavigate();
  const location = useLocation();
  const [tier, setTier] = useQueryParam("tier");
  const [fund, setFund] = useQueryParam("fund");
  const [reviewPriority, setReviewPriority] = useQueryParam("review_priority");
  const [includeCandidates, setIncludeCandidates] = useQueryParam("include_candidates", "false");
  const fundEnabled = lens.presentation === "investment" && configuration?.navigation.some(view => view.capability === "portfolio");
  const fundRefs = useApi<MonitoringReferences>(fundEnabled ? "/intel/investments/references" : null);
  const selectedFund = fundEnabled ? fund : "";
  const [type, setType] = useQueryParam("type");
  const [subject, setSubject] = useQueryParam("entity", "");
  const [heldValue, setHeld] = useQueryParam("held", "false");
  const held = heldValue === "true";
  const [sortValue, setSort] = useQueryParam("sort", "rank");
  const sort = sortValue === "recent" ? "recent" : "rank";
  const [daysValue, setDays] = useQueryParam("days", "3");
  const days = WINDOWS.includes(Number(daysValue)) ? Number(daysValue) : 3;
  const [selectedId, setSelected] = useQueryParam("selected", "", true);
  const qs = new URLSearchParams({ audience, days: String(days), sort });
  if (tier) qs.set("tier", tier);
  if (type) qs.set("type", type);
  if (subject) qs.set("entity", subject);
  if (held) qs.set("held", "true");
  if (selectedFund) { qs.set("fund", selectedFund); qs.set("include_candidates", includeCandidates); if (reviewPriority) qs.set("review_priority", reviewPriority); }
  const filterPath = `/intel/feed?${qs}`;
  const [browseRevision, setBrowseRevision] = useState(0);
  const path = `${filterPath}&view_revision=${browseRevision}`;
  const feed = useApi<PagedFeed>(path);
  const feedKey = JSON.stringify([path, asOf, tokenValue]);
  const [freshResult, setFresh] = useState<{ key: string; data: PagedFeed } | null>(null);
  const fresh = freshResult?.key === feedKey ? freshResult.data : null;
  const refs = useRef<(HTMLElement | null)[]>([]);
  const dd = useDeepDive();

  useEffect(() => { setFresh(null); }, [feedKey]);

  // Poll every 60s; never reshuffle under the reader: new items wait behind an "N new" pill.
  useInterval(() => { api.get<PagedFeed>(filterPath).then((data) => setFresh({ key: feedKey, data })).catch(() => undefined); }, asOf ? null : 60_000);
  const shownIds = useMemo(() => new Set(arr<Card>(feed.data?.insights).map((c) => c.id)), [feed.data]);
  const newCount = fresh ? arr<Card>(fresh.insights).filter((c) => !shownIds.has(c.id)).length : 0;

  const [extra, setExtra] = useState<{ key: string; base: PagedFeed; items: Card[]; page: PagedFeed } | null>(null);
  const [pageRequest, setPageRequest] = useState<{ key: string; base: PagedFeed; error?: string; loading: boolean } | null>(null);
  const currentFeed = useRef({ key: feedKey, data: feed.data });
  currentFeed.current = { key: feedKey, data: feed.data };
  const extraCurrent = extra?.key === feedKey && extra.base === feed.data ? extra : null;
  const requestCurrent = pageRequest?.key === feedKey && pageRequest.base === feed.data ? pageRequest : null;
  const page = extraCurrent?.page ?? feed.data;
  const loadMore = async () => {
    const base = feed.data;
    if (!base || page?.next_offset == null || requestCurrent?.loading) return;
    const key = feedKey;
    setPageRequest({ key, base, loading: true });
    try {
      // Use the server-issued results cutoff without selecting global replay mode.
      const params = new URLSearchParams(qs);
      params.set("offset", String(page.next_offset));
      if (base.as_of) params.set("snapshot_at", base.as_of);
      const next = await api.get<PagedFeed>(`/intel/feed?${params}`);
      if (currentFeed.current.key !== key || currentFeed.current.data !== base) return;
      setExtra({ key, base, items: [...(extraCurrent?.items ?? []), ...arr<Card>(next.insights)], page: next });
      setPageRequest({ key, base, loading: false });
    } catch (error) {
      if (currentFeed.current.key === key && currentFeed.current.data === base)
        setPageRequest({ key, base, loading: false, error: error instanceof Error ? error.message : "Unable to load more findings" });
    }
  };
  const cards = useMemo(() => Array.from(new Map(
    [...arr<Card>(feed.data?.insights), ...(extraCurrent?.items ?? [])].map(card => [card.id, card])
  ).values()), [feed.data, extraCurrent]);
  const grouping = selectedFund ? ["critical", "high", "medium", "unknown", "low"] : TIERS;
  const priorityOf = (card: Card) => selectedFund ? card.fund_relevance?.review_priority ?? "unknown" : String(card.tier ?? "low");
  const flat = sort === "rank" ? grouping.flatMap(t => cards.filter(c => priorityOf(c) === t)).concat(cards.filter(c => !grouping.includes(priorityOf(c)))) : cards;

  const types = useMemo(() => Array.from(new Set([type, ...cards.map((c) => c.type ?? "")].filter(Boolean))).sort(), [cards, type]);
  const subjects = useMemo(() => Array.from(new Set([subject, ...cards.flatMap((c) => arr<string>(c.entities))].filter(Boolean))).sort(), [cards, subject]);

  const sel = Math.max(0, flat.findIndex((card) => card.id === selectedId));
  const cur = flat[sel];
  const openCurrent = () => cur && nav(`/intel/insight/${encodeURIComponent(cur.id)}`, { state: { from: location.pathname + location.search } });
  const focus = (i: number) => { const n = Math.max(0, Math.min(flat.length - 1, i)); if (flat[n]) setSelected(flat[n].id); refs.current[n]?.scrollIntoView({ block: "nearest" }); refs.current[n]?.focus({ preventScroll: true }); };
  useHotkeys({
    j: () => focus(sel + 1), k: () => focus(sel - 1),
    o: openCurrent,
    Enter: openCurrent,
    "+": () => cur && !readOnly && act(() => sendFeedback(cur.id, audience, 1), "▲ Marked useful"),
    "=": () => cur && !readOnly && act(() => sendFeedback(cur.id, audience, 1), "▲ Marked useful"),
    "-": () => cur && !readOnly && act(() => sendFeedback(cur.id, audience, -1, "not_material"), "▼ Marked not useful (not material)"),
    w: () => cur && !readOnly && act(() => createWatch(cur.claim ?? cur.id, "insight", cur.id), "Added to Monitoring"),
    d: () => cur && !readOnly && dd.run({ insight_id: cur.id }),
  }, flat.length > 0);

  const data = feed.data;
  const note = data?.note;
  const variant = lens.presentation === "technical" ? "ai" : lens.presentation === "investment" ? "pm" : "generic";
  let idx = -1;
  return (
    <div className="today">
      <div style={{ minWidth: 0 }}>
        <div className="overview-heading">
          <div><div className="eyebrow">Research workspace</div>
          <h1 className="page">{viewLabel(configuration, "feed", "Overview")}</h1><p className="overview-description">What changed, why it matters, and what needs your attention.</p></div>
          <span className="audience-label">{lens.name}</span>
        </div>
        {data?.sample_only && <div className="banner" role="note">Only sample findings match this view. They demonstrate the workflow; real coverage requires permitted sources and successful collection.</div>}
        <FirstInvestigationGuide />
        {data && <StatusBanners banners={data.banners} hideReplay />}
        {creatingFinding && <PublishInsight onClose={() => setCreatingFinding(false)} onChange={() => setBrowseRevision(value => value + 1)} />}
        <div className="overview-actions"><button className="btn" disabled={readOnly} title={readOnly ? "Read-only or historical view" : undefined} onClick={() => setCreatingFinding(true)}>Create finding</button>{configuration?.navigation.some((v) => v.capability === "chat") && <Link className="btn" to="/intel/ask">Start research</Link>}{configuration?.navigation.some((v) => v.capability === "watch") && <Link className="btn" to="/intel/watch">Review monitoring</Link>}<Link className="btn" to="/intel/tasks">Research tasks</Link></div>
        {note && <section className="panel note-strip" aria-label="Latest report">
          <div className="row between">
            <span className="label">{note.title ?? "Research update"} · {dt(note.at)} {isSample(note) && <span className="badge warn">Sample data</span>}</span>
            {note && <Link to={`/intel/reports/${encodeURIComponent(note.id)}`} className="small">Read report →</Link>}
          </div>
          {note.top_call ? <div style={{ marginTop: 4 }}><span className="label">Key takeaway</span> <TopCall v={note.top_call} /></div> : null}
        </section>}
        {fundEnabled && <section className="panel stack"><label>Fund review<SelectField value={fund} onValueChange={setFund}><SelectOption value="">Choose a fund for material developments</SelectOption>{fundRefs.data?.funds.map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label>{fundRefs.error && <p role="alert">{fundRefs.error}</p>}{selectedFund && <><p className="small muted">Shared relevance for this fund. Priority is separate from evidence status. Missing holdings or direction stay unknown.</p><label><input type="checkbox" checked={includeCandidates === "true"} onChange={e => setIncludeCandidates(String(e.target.checked))} />Include off-portfolio candidates</label>{data?.fund_context && <p className="small muted">{data.fund_context.coverage ? `${data.fund_context.coverage.holdings_scope.replaceAll("_", " ")} · ${data.fund_context.coverage.freshness_status} holdings` : "No accepted holdings snapshot; relevance is unknown."}{data.fund_context.coverage?.sample_inputs && <span className="badge warn">Sample inputs</span>}</p>}</>}</section>}
        <div className="feed-section-heading"><h2>Latest findings</h2><span className="small muted">{cards.length}{page?.total != null ? ` of ${page.total}` : ""} matching findings · {days === 1 ? "Past 24 hours" : `Past ${days} days`}</span></div>

        <div className="filters" role="group" aria-label="Filters">
          <span className="label">Filter by</span>
          <SelectField value={tier} onValueChange={selectedValue => setTier(selectedValue)} aria-label="Priority"><SelectOption value="">All priorities</SelectOption>{TIERS.map((t) => <SelectOption key={t} value={t}>{t}</SelectOption>)}</SelectField>
          {selectedFund && <SelectField value={reviewPriority} onValueChange={setReviewPriority} aria-label="Fund review priority"><SelectOption value="">All fund review priorities</SelectOption>{grouping.map(value => <SelectOption key={value} value={value}>{value}</SelectOption>)}</SelectField>}
          <SelectField value={type} onValueChange={selectedValue => setType(selectedValue)} aria-label="Type"><SelectOption value="">All types</SelectOption>{types.map((t) => <SelectOption key={t} value={t}>{t.replace(/_/g, " ")}</SelectOption>)}</SelectField>
          <SelectField value={subject} onValueChange={selectedValue => setSubject(selectedValue)} aria-label="Subject"><SelectOption value="">All subjects</SelectOption>{subjects.map((l) => <SelectOption key={l} value={l}>{readableName(l)}</SelectOption>)}</SelectField>
          {lens.presentation === "investment" && <label className="check"><input type="checkbox" checked={held} onChange={(e) => setHeld(String(e.target.checked))} /> In portfolio</label>}
          <SelectField value={days} onValueChange={selectedValue => setDays(selectedValue)} aria-label="Window"><SelectOption value={1}>24h</SelectOption><SelectOption value={3}>3 days</SelectOption><SelectOption value={7}>7 days</SelectOption><SelectOption value={14}>14 days</SelectOption><SelectOption value={30}>30 days</SelectOption><SelectOption value={90}>90 days</SelectOption></SelectField>
          <SelectField value={sort} onValueChange={selectedValue => setSort(selectedValue as "rank" | "recent")} aria-label="Sort"><SelectOption value="rank">Priority first</SelectOption><SelectOption value="recent">Most recent</SelectOption></SelectField>
        </div>
        {newCount > 0 && (
          <button className="new-pill" onClick={() => { setBrowseRevision(value => value + 1); setFresh(null); document.getElementById("workspace-scroll")?.scrollTo({ top: 0 }); }}>↑ {newCount} new</button>
        )}
        {dd.card}
        {!data ? <Loading error={feed.error} /> : (
          <>
            {data.earlier_priority && !tier && <EarlierPriority earlier={data.earlier_priority} days={days} onWiden={(d) => setDays(String(d))} />}
            {data.nothing_material && (data.nothing_material.reviewed ?? 0) > 0 && <NothingMaterial nm={data.nothing_material} coverageIncomplete={data.banners?.some((b) => ["stale", "budget"].includes(b.kind))} />}
            {!flat.length && <OverviewGuide emptyReason={data.empty_reason ?? "no_relevant_findings"} onClear={() => { setTier(""); setType(""); setSubject(""); setHeld("false"); setReviewPriority(""); setFund(""); setDays("14"); }} />}
            {sort === "rank" ? grouping.map((t) => {
              const group = flat.filter((c) => priorityOf(c) === t);
              if (!group.length) return null;
              return (
                <section key={t} aria-label={`${t} tier`}>
                  <div className="group-h">{selectedFund ? <span className="label">Fund review: {t}</span> : <TierBadge tier={t} />}<span className="small muted">{group.length}</span></div>
                  {group.map((c) => { idx += 1; const i = idx; return (
                    <InsightCard key={c.id} card={c} variant={variant} audience={audience} selected={i === sel}
                      ref={(el) => { refs.current[i] = el; }} onFocus={() => { if (selectedId !== c.id) setSelected(c.id); }} />
                  ); })}
                </section>
              );
            }) : flat.map((c, i) => (
              <InsightCard key={c.id} card={c} variant={variant} audience={audience} selected={i === sel}
                ref={(el) => { refs.current[i] = el; }} onFocus={() => { if (selectedId !== c.id) setSelected(c.id); }} />
            ))}
            {flat.length > 0 && (
              <div className="panel sentinel small">
                {page?.has_more ? <>
                  <p>{cards.length} of {page.total} matching findings shown. More findings remain in these filters.</p>
                  <button className="btn" disabled={requestCurrent?.loading} onClick={() => void loadMore()}>{requestCurrent?.loading ? "Loading…" : "Load more"}</button>
                </> : <>End of matching findings{data.as_of ? ` as of ${dt(data.as_of)}` : ""} · <Link to="/intel/filtered">Review excluded items →</Link></>}
                {requestCurrent?.error && <p role="alert">{requestCurrent.error}</p>}
                {extraCurrent && <p className="muted">Results can change as research is updated. <button className="btn" onClick={() => setBrowseRevision(value => value + 1)}>Refresh results</button> to restart from the latest ranking.</p>}
              </div>
            )}
          </>
        )}
        <TrendsPreview entityId={subject || undefined} fundId={selectedFund || undefined} snapshotId={data?.fund_context?.snapshot_id} />
        {data?.funnel?.length ? <details className="pipeline-disclosure"><summary>Processing details <span className="muted">View processing activity</span></summary><Funnel steps={data.funnel} /></details> : null}
        {data && arr(data.source_updates).length > 0 && (
          <section className="panel source-updates" aria-label="Latest source updates">
            <div className="row between"><h2 className="source-heading">Latest source updates</h2><span className="badge">Collected sources</span></div>
            <p className="small muted">Original articles from tracked sources. These have not been assessed as verified insights.</p>
            {data.source_updates!.map((item) => (
              <article key={item.id} className="source-update">{isSample(item) && <span className="badge warn">Sample data</span>}
                <div className="small muted">{item.source} · {item.published_at ? `Published ${dt(item.published_at)}` : `Collected ${dt(item.collected_at)}`}</div>
                {item.url && /^https?:\/\//i.test(item.url) ? <a href={item.url} target="_blank" rel="noopener noreferrer">{item.title} <span aria-hidden>↗</span></a> : <span>{item.title}</span>}
              </article>
            ))}
          </section>
        )}
      </div>
      <RightRail audience={audience} fundId={selectedFund || undefined} />
    </div>
  );
}
