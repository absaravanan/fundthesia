import { Link } from "react-router";
import { dt } from "../../format";

export interface ModelInputLink {
  published_assumption_id: string; case: string; field: string; rationale: string; thesis_id?: string | null;
  title?: string; statement?: string; published_at?: string; model_input_value?: unknown; expectation?: unknown; attribution?: string;
}
export function ModelInputLinks({ links, fundId }: { links: ModelInputLink[]; fundId: string }) {
  if (!links.length) return <p className="small muted">No approved assumption links were selected for this model revision.</p>;
  return <div className="stack"><p className="small muted">These relationships are declared by the analyst. An approved expectation does not automatically replace, scale or verify the model input. Approved excerpts retain their approval-time context; current source entitlement needs separate review.</p>{links.map((link, index) => <section className="panel stack" key={`${link.published_assumption_id}:${link.case}:${link.field}:${index}`}><p><b>{link.title ?? link.published_assumption_id}</b> → {link.case} / {link.field.replaceAll("_", " ")}</p><p className="small">{link.statement}</p><p className="small">Model input: {link.model_input_value == null ? "Missing" : typeof link.model_input_value === "object" ? JSON.stringify(link.model_input_value) : String(link.model_input_value)}. {link.rationale}</p>{link.expectation != null && <details><summary>Original approved expectation and dimensions</summary><pre style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(link.expectation, null, 2)}</pre></details>}{link.thesis_id && <Link className="small" to={`/intel/theses/${encodeURIComponent(link.thesis_id)}?fund=${encodeURIComponent(fundId)}#structured-assumptions`}>Open thesis and approved assumptions</Link>}<p className="small muted">Approved revision {link.published_assumption_id}{link.published_at ? ` · ${dt(link.published_at)}` : ""}.</p></section>)}</div>;
}
