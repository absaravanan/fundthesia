import { SelectField, SelectOption } from "../../components/SelectField";
import { ResourceManager } from "../../components/ResourceManager";
import { REPORT_NAMES, REPORT_PURPOSES, isSample } from "../../product";
import { viewLabel } from "../../workspace";
import { Link, useLocation, useNavigate } from "react-router";
import { useState } from "react";
import { InvestmentReportBuilder } from "../../components/investments/InvestmentReportBuilder";
import type { MonitoringReferences } from "../../components/investments/monitorTypes";
import { Empty, Loading, PageHead } from "../../components/ui";
import { arr, dt } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { useApp } from "../../context";

interface Brief { visibility?: string; id: string; kind?: string; key?: string; title?: string; status?: string; audience?: string; period?: string; language?: string; lint_ok?: boolean; at?: string }

const KINDS: [string, string][] = [["", "all types"], ["note", "briefings"], ["digest", "digests"], ["book_review", "portfolio reviews"],
  ["thesis_review", "thesis reviews"], ["memo", "research memos"], ["radar", "trend reports"], ["investment_brief", "investment meeting briefs"]];

export default function Reports() {
  const location = useLocation();
  const { configuration, me, readOnly, asOf } = useApp();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(() => new URLSearchParams(location.search).has("reports_preview_task"));
  const portfolio = configuration?.navigation.some(view => view.capability === "portfolio");
  const refs = useApi<MonitoringReferences>(portfolio ? "/intel/investments/references" : null);
  const [fund, setFund] = useQueryParam("fund");
  const [revise, setRevise] = useQueryParam("revise");
  const canCreate = portfolio && !readOnly && !asOf && ["analyst", "operator", "admin"].includes(me?.role ?? "");
  const audiences = configuration?.settings.audiences ?? [];
  const [kind, setKind] = useQueryParam("kind");
  const [audience, setAudience] = useQueryParam("audience");
  const [since, setSince] = useQueryParam("since");
  const [status, setStatus] = useQueryParam("status", "published,saved");
  const qs = new URLSearchParams();
  if (kind) qs.set("kind", kind);
  if (audience) qs.set("audience", audience);
  if (since) qs.set("since", since);
  if (fund) qs.set("fund", fund);
  if (status !== "all") qs.set("status", status);
  const { data, error } = useApi<Brief[]>(`/intel/reports${qs.toString() ? `?${qs}` : ""}`);
  const optional: Record<string, string> = { book_review: "portfolio", thesis_review: "theses", radar: "benchmarking", investment_brief: "portfolio" };
  const kinds = KINDS.filter(([kind]) => !optional[kind] || configuration?.navigation.some((view) => view.capability === optional[kind]) || data?.some((row) => row.kind === kind));
  return (
    <div>
      <PageHead title={viewLabel(configuration, "reports", "Reports")} sub="Saved research outputs. Private meeting records and published reports retain their own sharing and revision rules."
        right={<Link to="/intel/reports/corrections" className="btn">Corrections log →</Link>} />
      <details><summary>Report management</summary><ResourceManager resource="reports" label="report" /></details>
      {portfolio && <div className="row" style={{ marginBlock: 12 }}><button disabled={!canCreate} onClick={() => setCreating(true)}>Create investment meeting brief</button><p className="small muted">Freeze an accepted portfolio and selected research into an immutable meeting record.</p></div>}
      {(creating || revise) && canCreate && <InvestmentReportBuilder key={revise || "new"} initialFund={fund || undefined} previousReportId={revise || undefined} onClose={() => { setCreating(false); setRevise(""); }} onSaved={id => { setCreating(false); navigate(`/intel/reports/${encodeURIComponent(id)}`); }} />}
      <div className="filters">
        <span className="label">filters</span>
        <SelectField value={status} onValueChange={setStatus} aria-label="Report status">
          <SelectOption value="published,saved">Published and saved</SelectOption>
          <SelectOption value="blocked">Blocked attempts</SelectOption>
          <SelectOption value="pending">Pending</SelectOption>
          <SelectOption value="all">All unarchived reports</SelectOption>
        </SelectField>
        {portfolio && <SelectField value={fund} onValueChange={setFund} aria-label="Fund"><SelectOption value="">All funds and unscoped reports</SelectOption>{refs.data?.funds.map(row => <SelectOption key={row.id} value={row.id}>{row.name}</SelectOption>)}</SelectField>}
        <SelectField value={kind} onValueChange={selectedValue => setKind(selectedValue)} aria-label="Type">{kinds.map(([k, l]) => <SelectOption key={k} value={k}>{l}</SelectOption>)}</SelectField>
        <SelectField value={audience} onValueChange={selectedValue => setAudience(selectedValue)} aria-label="Audience">
          <SelectOption value="">all audiences</SelectOption>{audience && !audiences.some((item) => item.id === audience) && <SelectOption value={audience}>{audience}</SelectOption>}{audiences.map((audience) => <SelectOption key={audience.id} value={audience.id}>{audience.name}</SelectOption>)}
        </SelectField>
        <label className="row small muted" style={{ gap: 4 }}>since <input type="date" value={since} onInput={(e) => setSince(e.currentTarget.value)} onChange={(e) => setSince(e.target.value)} aria-label="Since date" /></label>
      </div>
      {!data ? <Loading error={error} /> : arr(data).length === 0 ? <Empty>No reports match.</Empty> : (
        <section className="panel table-wrap reports-table">
          <table>
            <thead><tr><th>When</th><th>Title</th><th>Type</th><th>Audience & privacy</th><th>Status</th><th>Details</th></tr></thead>
            <tbody>{arr<Brief>(data).map((r) => (
              <tr key={r.id}>
                <td className="num muted">{dt(r.at)}</td>
                <td><Link to={`/intel/reports/${encodeURIComponent(r.id)}`} state={{ from: location.pathname + location.search }}>{r.title ?? r.id}</Link><p className="small muted">{REPORT_PURPOSES[r.kind ?? ""] ?? "Saved research output"}</p>{isSample(r) && <span className="badge warn">Sample data</span>}{r.period && <span className="small muted"> · {r.period}</span>}{r.language && r.language !== "en" && <span className="badge" style={{ marginLeft: 4 }}>{r.language}</span>}</td>
                <td><span className="badge">{REPORT_NAMES[r.kind ?? ""] ?? r.kind}</span></td>
                <td className="small">{audiences.find((audience) => audience.id === r.audience)?.name ?? r.audience ?? "–"}<div>{r.visibility === "private" ? "Private" : r.visibility === "workspace" ? "Workspace" : "Scope not recorded"}</div></td>
                <td><span className={`badge ${r.status === "published" ? "ok" : r.status === "blocked" ? "bad" : ""}`}>{r.status}</span></td>
                <td><details><summary>Format checks{r.status === "blocked" && r.lint_ok === false ? " — action blocked" : ""}</summary>{r.lint_ok === false ? <span className="badge bad">Needs formatting</span> : r.lint_ok ? <span className="badge ok">✓</span> : "Not recorded"}</details></td>
              </tr>
            ))}</tbody>
          </table>
        </section>
      )}
    </div>
  );
}
