import { Link } from "react-router";
import { Empty, Loading, PageHead } from "../../components/ui";
import { arr, dt } from "../../format";
import { useApi } from "../../hooks";

interface Corr { insight?: string; supersedes?: string; kind?: string; note?: string; claim?: string; old_claim?: string; at?: string }

export default function Corrections() {
  const { data, error } = useApi<Corr[]>("/intel/reports/corrections");
  return (
    <div style={{ maxWidth: 900 }}>
      <PageHead title="Corrections log" sub={<>Every update, correction and retraction, with what it replaced. <Link to="/intel/reports">← Reports</Link></>} />
      {!data ? <Loading error={error} /> : arr(data).length === 0 ? <Empty>No corrections issued.</Empty> : arr<Corr>(data).map((c, k) => (
        <section key={k} className="panel">
          <div className="row small"><span className={`badge b-${c.kind ?? "update"}`}>{c.kind}</span><span className="muted">{dt(c.at)}</span></div>
          <div style={{ marginTop: 6 }}><Link to={`/intel/insight/${encodeURIComponent(c.insight ?? "")}`}>{c.claim ?? c.insight}</Link></div>
          {c.old_claim && <div className="small"><span className="label">was</span> <span className="struck">{c.old_claim}</span> {c.supersedes && <Link to={`/intel/insight/${encodeURIComponent(c.supersedes)}`} className="small">({c.supersedes})</Link>}</div>}
          {c.note && <div className="small muted">{c.note}</div>}
        </section>
      ))}
    </div>
  );
}
