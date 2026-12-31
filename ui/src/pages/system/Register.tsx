import { SelectField, SelectOption } from "../../components/SelectField";
import { entityHref } from "../../workspace";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { ReviewDialog } from "../../components/admin/ReviewDialog";
import { api } from "../../api";
import { Empty, Loading, PageHead, Section, Tabs } from "../../components/ui";
import { useApp } from "../../context";
import { arr, dt, num, obj, pct, str } from "../../format";
import { useApi, useQueryParam } from "../../hooks";

interface Entity { id: string; kind?: string; name?: string; status?: string; tier?: string; attrs?: Record<string, unknown> }
interface Change { seq: number; action?: string; args?: unknown; actor?: string; outcome?: string; rationale?: string; reject_reason?: string; at?: string; reverted?: boolean; revertible?: boolean }
interface Cand { id: string; kind?: string; name?: string; score?: number; sources?: unknown[]; evidence?: unknown[]; linked_entity?: string }
interface Cov { entities?: { entity?: string; name?: string; items?: number; attributed?: number; share?: number | null; blind_spot?: boolean; channels?: number; sources?: number }[]; days?: number }

const BLIND = 0.7;

export function Entities() {
  const { configuration } = useApp();
  const { data, error } = useApi<{ counts?: Record<string, unknown>; entities?: Record<string, Entity> | Entity[] }>("/system/register");
  const [kind, setKind] = useQueryParam("kind");
  const [q, setQ] = useQueryParam("q", "", true);
  const list = useMemo(() => {
    const e = data?.entities;
    const all = Array.isArray(e) ? e : Object.values(obj(e)) as Entity[];
    return all.filter((x) => (!kind || x.kind === kind) && (!q || `${x.name} ${x.id}`.toLowerCase().includes(q.toLowerCase())));
  }, [data, kind, q]);
  if (!data) return <Loading error={error} />;
  const counts = Object.entries(obj(data.counts));
  const kinds = Array.from(new Set((Array.isArray(data.entities) ? data.entities : Object.values(obj(data.entities)) as Entity[]).map((x) => x.kind ?? ""))).filter(Boolean);
  return (
    <>
      <div className="tiles">{counts.map(([k, v]) => <div key={k} className="tile"><div className="label">{k}</div><div className="v">{typeof v === "object" ? Object.entries(obj(v)).map(([a, b]) => `${a} ${str(b)}`).join(" · ") : num(v)}</div></div>)}</div>
      <div className="filters">
        <SelectField value={kind} onValueChange={selectedValue => setKind(selectedValue)} aria-label="Kind"><SelectOption value="">all kinds</SelectOption>{kinds.map((k) => <SelectOption key={k}>{k}</SelectOption>)}</SelectField>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="filter by name" aria-label="Filter" />
        <span className="small muted">{list.length} entities</span>
      </div>
      <section className="panel table-wrap">
        <table><thead><tr><th>Name</th><th>Kind</th><th>Status</th><th>Tier</th><th>Identity confidence</th></tr></thead>
          <tbody>{list.slice(0, 400).map((x) => {
            const conf = obj(x.attrs).identity_confidence ?? obj(x.attrs).confidence;
            const href = entityHref(configuration, x);
            return (
              <tr key={x.id}>
                <td>{href ? <Link to={href}>{x.name ?? x.id}</Link> : x.name ?? x.id} <span className="mono small muted">{x.id}</span></td>
                <td><span className="badge">{x.kind}</span></td>
                <td><span className={`badge ${x.status === "core" ? "ok" : x.status === "candidate" ? "warn" : ""}`}>{x.status}</span></td>
                <td>{x.tier ?? "–"}</td>
                <td>{conf != null ? pct(conf) : "–"}</td>
              </tr>
            );
          })}</tbody></table>
      </section>
    </>
  );
}

function Coverage() {
  const { data, error } = useApi<Cov>("/system/register/coverage");
  if (!data) return <Loading error={error} />;
  const subjects = arr<NonNullable<Cov["entities"]>[number]>(data.entities);
  return (
    <section className="panel table-wrap">
      <div className="small muted" style={{ marginBottom: 8 }}>Share of in-window items attributed to a registered entity ({data.days ?? 90} days). Below 70% marks a blind spot.</div>
      <table><thead><tr><th>Entity</th><th className="n">Items</th><th className="n">Attributed</th><th>Coverage</th><th className="n">Channels</th><th /></tr></thead>
        <tbody>{subjects.map((l, k) => {
          const blind = l.blind_spot ?? (l.share == null || l.share < BLIND);
          return (
            <tr key={k} className={blind ? "blind" : ""}>
              <td>{l.name ?? l.entity}</td>
              <td className="n">{num(l.items)}</td><td className="n">{num(l.attributed)}</td>
              <td><div className="row"><div className="bar" style={{ width: 100 }}><span style={{ width: `${Math.round((l.share ?? 0) * 100)}%`, background: blind ? "var(--ai)" : undefined }} /></div><span className="num">{l.share == null ? "–" : pct(l.share)}</span></div></td>
              <td className="n">{num(l.channels)}</td>
              <td>{blind && <span className="badge warn">⚠ blind spot</span>}</td>
            </tr>
          );
        })}</tbody></table>
    </section>
  );
}

function Changelog() {
  const { data, error, reload } = useApi<Change[]>("/system/register/changelog?limit=100");
  const { readOnly, isOperator } = useApp();
  const [review, setReview] = useState<Change | null>(null);
  if (!data) return <Loading error={error} />;
  if (!arr(data).length) return <Empty>No coverage changes yet.</Empty>;
  return (
    <><section className="panel table-wrap">
      <table><thead><tr><th>#</th><th>When</th><th>Action</th><th>Args</th><th>Actor</th><th>Outcome</th><th>Rationale</th><th /></tr></thead>
        <tbody>{arr<Change>(data).map((c) => (
          <tr key={c.seq}>
            <td className="num">{c.seq}</td><td className="num muted small">{dt(c.at)}</td>
            <td className="mono small">{c.action}</td>
            <td className="mono small" style={{ maxWidth: 260, overflowWrap: "anywhere" }}>{str(c.args).slice(0, 160)}</td>
            <td className="small">{c.actor}</td>
            <td><span className={`badge ${c.outcome === "applied" || c.outcome === "ok" ? "ok" : c.outcome === "rejected" ? "bad" : ""}`}>{c.outcome}</span></td>
            <td className="small">{c.reject_reason ?? c.rationale ?? "–"}</td>
            <td>{c.outcome === "applied" && !c.reverted && c.revertible !== false && <button disabled={readOnly || !isOperator} onClick={() => setReview(c)}>↶ Revert</button>}</td>
          </tr>
        ))}</tbody></table>
    </section>{review && <ReviewDialog title={`Revert change #${review.seq}`} confirm="Revert change" requiredReason onClose={() => setReview(null)} onConfirm={async (form) => {
      await api.post(`/system/register/changelog/${review.seq}/revert`, { reason: String(form.get("rationale") ?? "").trim() });
      setReview(null); reload();
    }}><p className="small">Undo {review.action}. Dependent changes may prevent a revert.</p></ReviewDialog>}</>
  );
}

function Candidates() {
  const { data, error, reload } = useApi<Cand[]>("/system/register/candidates");
  const { readOnly, isOperator } = useApp();
  const [review, setReview] = useState<{ candidate: Cand; status: "promoted" | "rejected" } | null>(null);
  if (!data) return <Loading error={error} />;
  if (!arr(data).length) return <Empty>No proposed additions await review.</Empty>;
  return (
    <><section className="panel table-wrap">
      <table><thead><tr><th>Candidate</th><th>Kind</th><th className="n">Score</th><th>Sources</th><th /></tr></thead>
        <tbody>{arr<Cand>(data).map((c) => (
          <tr key={c.id}>
            <td>{c.name}</td><td><span className="badge">{c.kind}</span></td><td className="n">{num(c.score, 2)}</td>
            <td className="small">{arr(c.sources).map((s) => str(s)).join(", ")}</td>
            <td><div className="row"><button className="primary" disabled={readOnly || !isOperator} onClick={() => setReview({ candidate: c, status: "promoted" })}>Promote</button><button disabled={readOnly || !isOperator} onClick={() => setReview({ candidate: c, status: "rejected" })}>Reject</button></div></td>
          </tr>
        ))}</tbody></table>
    </section>{review && <ReviewDialog title={`${review.status === "promoted" ? "Promote" : "Reject"} ${review.candidate.name}`} confirm={review.status === "promoted" ? "Promote candidate" : "Reject candidate"} onClose={() => setReview(null)} onConfirm={async (form) => {
      await api.post(`/system/register/candidates/${encodeURIComponent(review.candidate.id)}`, {
        status: review.status, rationale: String(form.get("rationale") ?? "").trim(),
        entity: String(form.get("entity") ?? "").trim() || undefined,
        platform: String(form.get("platform") ?? "").trim() || undefined,
        handle: String(form.get("handle") ?? "").trim() || undefined,
        url: String(form.get("url") ?? "").trim() || undefined,
        connector_type: String(form.get("connector_type") ?? "") || undefined,
        channel_type: String(form.get("channel_type") ?? "news"),
      }); setReview(null); reload();
    }}><p className="small">{review.status === "promoted" ? "Add this candidate to the tracked register." : "Remove this candidate from the open review inbox."}</p>
      <p className="small muted">Sources: {arr(review.candidate.sources).map(str).join(", ")}</p>
      {review.status === "promoted" && ["identity", "channel"].includes(review.candidate.kind ?? "") && <><label className="small">Existing entity ID<input name="entity" defaultValue={review.candidate.linked_entity ?? ""} placeholder="Stable identifier from Directory" required className="w-full" /></label>
        {review.candidate.kind === "identity" ? <><label className="small">Platform<input name="platform" placeholder="e.g. bluesky" required className="w-full" /></label><label className="small">Handle<input name="handle" required className="w-full" /></label></> : <><label className="small">Source URL<input name="url" type="url" required className="w-full" /></label><label className="small">Channel purpose<SelectField aria-label="Channel purpose" name="channel_type" className="w-full" defaultValue={/changelog/i.test(review.candidate.name ?? "") ? "changelog" : "news"}><SelectOption value="news">News</SelectOption><SelectOption value="blog">Blog</SelectOption><SelectOption value="changelog">Changelog</SelectOption><SelectOption value="pricing">Pricing</SelectOption></SelectField></label><label className="small">Source type<SelectField aria-label="Source type" name="connector_type" className="w-full"><SelectOption value="page_diff">Web page</SelectOption><SelectOption value="rss">RSS / Atom feed</SelectOption></SelectField></label></>}
      </>}
    </ReviewDialog>}</>
  );
}

export default function Register() {
  const [tabValue, setTab] = useQueryParam("tab", "coverage");
  const tab = ["entities", "coverage", "changelog", "candidates"].includes(tabValue) ? tabValue : "coverage";
  return (
    <div>
      <PageHead title="Coverage management" sub="Manage tracked subjects, inspect source coverage and review proposed additions." />
      <Tabs tabs={[["coverage", "Coverage"], ["entities", "Entities"], ["changelog", "Changelog"], ["candidates", "Candidate inbox"]]} value={tab} onChange={setTab} />
      {tab === "entities" && <Entities />}
      {tab === "coverage" && <Section title="Coverage by tracked subject"><Coverage /></Section>}
      {tab === "changelog" && <Changelog />}
      {tab === "candidates" && <Candidates />}
    </div>
  );
}
