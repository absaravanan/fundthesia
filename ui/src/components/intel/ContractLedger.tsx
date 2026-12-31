import { Link } from "react-router";
import { readableName } from "../../product";
import { num, obj, str } from "../../format";

export function ContractLedger({ rows }: { rows: unknown[] }) {
  if (!rows.length) return <div className="small muted">No compute contracts recorded.</div>;
  return (
    <div className="table-wrap"><table>
      <thead><tr><th>Subject</th><th>Counterparty</th><th>Status</th><th className="n">Capacity MW</th><th className="n">Value</th><th>Term</th><th>Source</th></tr></thead>
      <tbody>{rows.map((r, k) => {
        const c = obj(r);
        return (
          <tr key={k}>
            <td>{readableName(str(c.entity_id ?? c.lab))}</td><td>{readableName(str(c.counterparty))}</td>
            <td><span className={`badge ${c.status === "signed" || c.status === "confirmed" ? "ok" : c.status === "rumoured" || c.status === "reported" ? "warn" : ""}`}>{str(c.status ?? "–")}</span></td>
            <td className="n">{num(c.capacity_mw)}</td>
            <td className="n">{c.value_usd != null ? `$${num(Number(c.value_usd) / 1e9, 1)}bn` : "–"}</td>
            <td className="small">{str(c.term ?? c.start ?? "")}{c.end ? `–${str(c.end)}` : ""}</td>
            <td>{c.insight_id ? <Link to={`/intel/insight/${encodeURIComponent(str(c.insight_id))}`} className="small">insight</Link> : "–"}</td>
          </tr>
        );
      })}</tbody>
    </table></div>
  );
}
