import { arr, num, obj, str } from "../../format";

export interface RuleRow { id?: string; when?: unknown; then?: Record<string, unknown> | unknown; hits?: number }
export interface RuleT {
  key?: string; version?: string; description?: string; inputs?: unknown; outputs?: unknown; hit?: string;
  rows?: RuleRow[]; sensitivity?: unknown;
}

function cond(v: unknown): string {
  if (v == null || v === "" || v === "-") return "any";
  if (typeof v === "string") return v;
  const o = obj(v);
  const e = Object.entries(o).filter(([, x]) => x !== null && x !== "" && x !== "-");
  return e.length ? e.map(([k, x]) => `${k} ${typeof x === "string" && /^[<>=!]/.test(x) ? x : `= ${str(x)}`}`).join(" ∧ ") : "any";
}

/** Read-only ZEN decision table: row id, conditions, outputs, rationale and hit counts. */
export function RuleTable({ rule }: { rule: RuleT }) {
  const rows = arr<RuleRow>(rule.rows);
  const sens = rule.sensitivity;
  const total = rows.reduce((a, r) => a + (Number(r.hits) || 0), 0);
  return (
    <section className="panel" data-testid={`rule-${rule.key}`}>
      <div className="row between">
        <div><b className="mono">{rule.key ?? "rule"}</b> <span className="badge">{rule.version ?? "v?"}</span>{rule.hit && <span className="badge" style={{ marginLeft: 4 }}>hit policy: {rule.hit}</span>}</div>
        <span className="small muted">{num(total)} hits · {rows.length} rows</span>
      </div>
      {rule.description && <div className="small muted" style={{ margin: "4px 0 8px" }}>{rule.description}</div>}
      {(arr(rule.inputs).length > 0 || arr(rule.outputs).length > 0) && (
        <div className="small mono muted" style={{ marginBottom: 8 }}>
          in: {arr(rule.inputs).map(str).join(", ") || "–"} → out: {arr(rule.outputs).map(str).join(", ") || "–"}
        </div>
      )}
      <div className="table-wrap">
        <table>
          <thead><tr><th>Row</th><th>When</th><th>Then</th><th>Rationale</th><th className="n">Hits</th></tr></thead>
          <tbody>
            {rows.length === 0 && <tr><td colSpan={5} className="muted">No rows.</td></tr>}
            {rows.map((r, i) => {
              const then = obj(r.then);
              const { rationale, ...rest } = then;
              const out = Object.keys(then).length ? Object.entries(rest).map(([k, v]) => `${k}=${str(v)}`).join(", ") : str(r.then);
              return (
                <tr key={r.id ?? i}>
                  <td><code>{r.id ?? i + 1}</code></td>
                  <td className="mono small">{cond(r.when)}</td>
                  <td className="mono small">{out || "–"}</td>
                  <td className="small">{rationale ? str(rationale) : <span className="muted">–</span>}</td>
                  <td className="n">{r.hits == null ? "–" : num(r.hits)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {sens != null && (
        <div className="small" style={{ marginTop: 8 }}>
          <span className="label">sensitivity</span>{" "}
          {typeof sens === "object" ? Object.entries(obj(sens)).map(([k, v]) => <span key={k} style={{ marginRight: 10 }}>{k === "kendall_tau" || k === "tau" ? "Kendall τ" : k} <b className="num">{typeof v === "number" ? num(v, 3) : str(v)}</b></span>) : str(sens)}
        </div>
      )}
    </section>
  );
}
