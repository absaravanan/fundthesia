import { ResourceManager } from "../../components/ResourceManager";
import { REPORT_NAMES, isSample } from "../../product";
import { RunLink } from "../../components/RunLink";
import { Link, useLocation, useParams } from "react-router";
import { api } from "../../api";
import { DebatePanel } from "../../components/intel/DebatePanel";
import { Markdown } from "../../components/intel/Markdown";
import { Kv, Loading, Section } from "../../components/ui";
import { ARROW, arr, dirOf, dt, obj, str } from "../../format";
import { useAction, useApi } from "../../hooks";
import { useApp } from "../../context";

interface ProductT {
  export_allowed?: boolean; investment_report?: boolean; sample?: boolean; snapshot_id?: string; knowledge_cutoff?: string; content_hash?: string;
  previous_report_id?: string | null; inputs?: Record<string, unknown>;
  verification?: { scope?: string; method?: string; numeric_claims?: unknown[] };
  dependency_status?: { as_of: string; contains_superseded_inputs: boolean; warnings: { kind: string; input_id: string; message: string }[] };
  id?: string; kind?: string; title?: string; body?: string; sections?: Record<string, unknown> | null; insight_ids?: string[]; evidence_ids?: string[];
  lint?: { errors?: unknown[]; warnings?: unknown[] } | null; verify?: unknown; status?: string; audience?: string; created_at?: string; language?: string;
  settled?: { insight_id?: string; ticker?: string; direction?: string; hit?: boolean | null }[]; run_id?: string;
  visibility?: "private" | "workspace";
}

function KeyFigures({ v }: { v: unknown }) {
  const list = Array.isArray(v) ? v : Object.entries(obj(v)).map(([label, value]) => ({ label, value }));
  if (!list.length) return null;
  return (
    <div className="tiles">
      {list.slice(0, 4).map((x, k) => {
        const o = obj(x);
        return <div key={k} className="tile"><div className="label">{str(o.label ?? o.name)}</div><div className="v">{str(o.value)}</div>{o.note != null && <div className="small muted">{str(o.note)}</div>}</div>;
      })}
    </div>
  );
}

export default function Report() {
  const { configuration, readOnly, asOf, me, isOperator } = useApp();
  const location = useLocation();
  const from = typeof location.state?.from === "string" && /^\/intel\/reports(?:\?|$)/.test(location.state.from) ? location.state.from : "/intel/reports";
  const { id = "" } = useParams();
  const { data, error, setData } = useApi<ProductT>(`/intel/reports/${encodeURIComponent(id)}`);
  const act = useAction();
  if (!data) return <Loading error={error} />;
  const sec = obj(data.sections);
  const misses = arr<NonNullable<ProductT["settled"]>[number]>(data.settled).filter((s) => s.hit === false);
  const hits = arr<NonNullable<ProductT["settled"]>[number]>(data.settled).filter((s) => s.hit === true);
  const errors = arr(obj(data.lint).problems ?? obj(data.lint).errors);
  const download = async () => {
    const md = await act(() => api.text(`/intel/reports/${encodeURIComponent(id)}/markdown`));
    if (md === undefined) return;
    const url = URL.createObjectURL(new Blob([md], { type: "text/markdown" }));
    const a = document.createElement("a");
    a.href = url; a.download = `${(data.title ?? id).replace(/[^\w.-]+/g, "_").slice(0, 80)}.md`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const print = async () => {
    const current = await act(async () => {
      const result = await api.get<ProductT>(`/intel/reports/${encodeURIComponent(id)}`);
      if (result.export_allowed === false) throw new Error("Current provider entitlement restricts report exports.");
      return result;
    });
    if (!current) return;
    setData(current);
    requestAnimationFrame(() => window.print());
  };
  return (
    <article style={{ maxWidth: 860 }}>
      <div className="row between no-print" style={{ marginBottom: 8 }}>
        <Link to={from} className="small">← Reports</Link>
        <div className="row">{data.export_allowed !== false ? <><button onClick={download}>⇩ Markdown</button><button onClick={print}>⎙ Print / PDF</button></> : <span className="small muted">Provider policy restricts report exports</span>}</div>
      </div>
      <div className="row small muted"><span className="badge">{REPORT_NAMES[data.kind ?? ""] ?? data.kind}</span>{isSample({ id: data.id ?? id, sample: data.sample }) && <span className="badge warn">Sample inputs</span>}<span className={`badge ${data.status === "published" ? "ok" : ""}`}>{data.status}</span>
        <span>{dt(data.created_at)}</span>{data.audience && <span>· {configuration?.settings.audiences.find((a) => a.id === data.audience)?.name ?? data.audience}</span>}
        {errors.length > 0 && <span className="badge bad">Format checks: {errors.length}</span>}</div>
      <h1 className="page" style={{ margin: "8px 0 12px" }}>{data.title ?? id}</h1>
      {data.visibility === "private" && <p className="banner">Private research · Only you can access this report.</p>}
      {data.investment_report && <section className="panel small stack"><p>Immutable selected research · Knowledge cutoff {dt(data.knowledge_cutoff)} · Deterministic report, independent of model availability.</p><p>Numerical provenance checks cover values rendered from frozen inputs. Source quotations and analyst judgments retain their authorship and limitations.</p>{data.previous_report_id && <Link to={`/intel/reports/${encodeURIComponent(data.previous_report_id)}`}>Previous report revision →</Link>}</section>}
      {data.investment_report && configuration?.navigation.some(view => view.capability === "portfolio") && !readOnly && !asOf && ["analyst", "operator", "admin"].includes(me?.role ?? "") && (data.visibility === "private" || isOperator) && <Link className="btn no-print" to={`/intel/reports?revise=${encodeURIComponent(id)}`}>Create revised brief →</Link>}
      {data.dependency_status && data.dependency_status.warnings.length > 0 && <section className="banner" role="status"><strong>{data.dependency_status.contains_superseded_inputs ? "Contains superseded inputs" : "Input review needed"}</strong><p className="small">Dependency review as of {dt(data.dependency_status.as_of)}. Saved report text and its frozen inputs are unchanged.</p><ul>{data.dependency_status.warnings.map((warning, index) => <li key={index}>{warning.message}</li>)}</ul></section>}
      {errors.length > 0 && <div className="error-box" role="alert"><b>Research checks did not pass</b><ul>{errors.map((error, i) => <li key={i}>{str(error)}</li>)}</ul></div>}
      {!data.investment_report && <ResourceManager resource="reports" label="report" selectedId={id} />}
      <KeyFigures v={sec.key_figures ?? sec.figures} />
      <section className="panel"><Markdown text={data.body ?? ""} /></section>
      {sec.debate != null && <DebatePanel debate={sec.debate as never} />}
      {sec.grader != null && <Section title="Review result"><Kv entries={Object.entries(obj(sec.grader)).map(([k, v]) => [k, str(v)])} /></Section>}
      {!data.investment_report && <Section title="What we got wrong">
        {misses.length === 0 ? <div className="small muted">{hits.length ? `No settled misses among cited calls (${hits.length} settled hits).` : "No cited forecasts have settled yet."}</div> : (
          <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
            {misses.map((m, k) => <li key={k}>✕ {ARROW[dirOf(m.direction)]} {m.ticker ?? "?"} — <Link to={`/intel/insight/${encodeURIComponent(str(m.insight_id))}`}>{m.insight_id}</Link></li>)}
          </ul>
        )}
      </Section>}
      {data.investment_report && <details className="panel"><summary>Frozen input register and numerical provenance</summary><p className="small muted">{data.verification?.scope}</p><p className="small muted">Content fingerprint: {data.content_hash}</p><pre className="small" style={{ maxHeight: 500, overflow: "auto" }}>{JSON.stringify({ inputs: data.inputs, verification: data.verification }, null, 2)}</pre></details>}
      {arr(data.insight_ids).length > 0 && (
        <Section title={`Insights cited (${arr(data.insight_ids).length})`}>
          <div className="chips">{arr<string>(data.insight_ids).map((i) => <Link key={i} className="chip" to={`/intel/insight/${encodeURIComponent(i)}`}>{i}</Link>)}</div>
        </Section>
      )}
      {data.run_id && <div className="small"><RunLink id={data.run_id}>Run trace →</RunLink></div>}
    </article>
  );
}
