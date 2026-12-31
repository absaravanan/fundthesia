import { SelectField, SelectOption } from "../../components/SelectField";
import { useState } from "react";
import { Link } from "react-router";
import { Bar, Loading, PageHead, Section } from "../../components/ui";
import { arr, dt, num, obj, pct, str, usd } from "../../format";
import { useApi } from "../../hooks";

interface OpsT {
  slos?: unknown; budgets?: { budgets?: { scope?: string; scope_key?: string; period?: string; cap_usd?: number; spent_usd?: number; pct?: number | null; action?: string }[] } | unknown[];
  sources?: { name?: string; type?: string; status?: string; enabled?: boolean; last_success_at?: string | null; age_h?: number | null; stale?: boolean }[];
  dlq_depth?: number; rates?: Record<string, unknown>; watchdog?: unknown[];
}

const RATE_LABEL: Record<string, string> = { llm_calls_7d: "Model calls (7d)", verifier_drops_7d: "Excluded by evidence checks (7d)", cache_hit_rate: "Cache hit rate", abstention_rate: "Abstention rate", verifier_drop_rate: "Verifier drop rate" };

function SloTiles({ slos }: { slos: unknown }) {
  const list: [string, Record<string, unknown>][] = Array.isArray(slos)
    ? slos.map((s, k) => [str(obj(s).name ?? obj(s).slo ?? k), obj(s)])
    : Object.entries(obj(slos)).map(([k, v]) => [k, typeof v === "object" ? obj(v) : { value: v }]);
  if (!list.length) return <div className="small muted">No service targets defined.</div>;
  return (
    <div className="tiles">
      {list.map(([name, s]) => {
        const ok = s.ok ?? s.met ?? (s.breached != null ? !s.breached : undefined);
        const val = s.value ?? s.actual ?? s.current;
        return (
          <div key={name} className="tile" style={{ borderColor: ok === false ? "var(--bear)" : undefined }}>
            <div className="label">{name.replace(/_/g, " ")}</div>
            <div className="v">{typeof val === "number" ? (val <= 1 && /rate|pct|ratio|share/.test(name) ? pct(val, 1) : num(val, 2)) : str(val ?? "–")}</div>
            <div className="small">{ok === false ? <span style={{ color: "var(--bear)" }}>✕ breached</span> : ok === true ? <span style={{ color: "var(--agent)" }}>✓ met</span> : null}
              {s.target != null && <span className="muted"> · target {str(s.target)}</span>}</div>
          </div>
        );
      })}
    </div>
  );
}

export default function Ops() {
  const [sourceFilter, setSourceFilter] = useState("attention");
  const { data, error } = useApi<OpsT>("/system/ops");
  const summary = useApi<unknown>("/system/ops/summary");
  if (!data) return <Loading error={error} />;
  const budgets = Array.isArray(data.budgets) ? data.budgets : arr(obj(data.budgets).budgets);
  const sources = arr<NonNullable<OpsT["sources"]>[number]>(data.sources);
  const stale = sources.filter((s) => s.stale).length;
  const affected = sources.filter((source) => source.enabled !== false && (source.stale || source.status === "error"));
  const visibleSources = sourceFilter === "all" ? sources : affected;
  const rates = Object.entries(obj(data.rates));
  const sum = obj(summary.data);
  return (
    <div>
      <PageHead title="System health" sub="Check source coverage, research delays, spending limits and jobs needing attention."
        right={<div className="row"><Link to="/system/schedules" className="btn">Automations →</Link><Link to="/system/runs" className="btn">Workflow runs →</Link></div>} />
      {typeof summary.data === "string" ? <div className="banner info">{summary.data}</div> : sum.text || sum.summary ? <div className="banner info">ℹ {str(sum.text ?? sum.summary)}</div> : null}
      <section className="panel stack" aria-label="Issues needing attention"><h2>Needs attention</h2>
        {affected.length > 0 && <p>{affected.length} sources need attention. Research may miss developments until collection recovers. <Link to="/admin/connectors">Inspect sources →</Link></p>}
        {(data.dlq_depth ?? 0) > 0 && <p>{data.dlq_depth} jobs await recovery. <Link to="/admin/schedules">Review failed jobs →</Link></p>}
        {arr(data.watchdog).length > 0 && <><ul className="small">{arr(data.watchdog).map((value, index) => { const item = obj(value); return <li key={index}>{typeof value === "string" ? value : str(item.message ?? item.detail ?? item.status)}</li>; })}</ul><div className="row"><Link to="/admin/runs">Inspect workflow runs →</Link><Link to="/admin/schedules">Review automations →</Link></div></>}
        {!affected.length && !arr(data.watchdog).length && !(data.dlq_depth ?? 0) && <p className="small muted">No recorded issues need attention.{!sources.length && " No source coverage has been configured."}</p>}
      </section>
      <div className="tiles">
        <div className="tile"><div className="label">Sources</div><div className="v">{sources.length}</div><div className="small">{stale ? <span style={{ color: "var(--ai)" }}>⚠ {stale} stale</span> : <span style={{ color: "var(--agent)" }}>✓ No stale sources recorded</span>}</div></div>
        <div className="tile"><div className="label">Failed jobs</div><div className="v">{num(data.dlq_depth ?? 0)}</div><div className="small"><Link to="/system/schedules">Review failed jobs</Link></div></div>
        {rates.map(([k, v]) => <div key={k} className="tile"><div className="label">{RATE_LABEL[k] ?? k.replace(/_/g, " ")}</div><div className="v">{typeof v === "number" ? (v <= 1 ? pct(v, 1) : num(v, 2)) : str(v ?? "–")}</div></div>)}
      </div>
      <Section title="Service targets"><SloTiles slos={data.slos} /></Section>
      <div className="two-col">
        <Section title="Source freshness"><label className="small">Show sources <SelectField aria-label="Source status" value={sourceFilter} onValueChange={selectedValue => setSourceFilter(selectedValue)}><SelectOption value="attention">Needs attention ({affected.length})</SelectOption><SelectOption value="all">All sources ({sources.length})</SelectOption></SelectField></label>
          {visibleSources.length === 0 ? <div className="small muted">No sources match this view.</div> : (
            <div className="table-wrap"><table>
              <thead><tr><th>Source</th><th>Type</th><th>Status</th><th>Last success</th><th className="n">Age</th></tr></thead>
              <tbody>{visibleSources.map((s, k) => (
                <tr key={k} className={s.stale ? "blind" : ""}>
                  <td>{s.name}{s.enabled === false && <span className="badge" style={{ marginLeft: 4 }}>disabled</span>}</td>
                  <td className="small mono">{s.type}</td>
                  <td>{s.stale ? <span className="badge warn">⚠ stale</span> : <span className={`badge ${s.status === "error" ? "bad" : "ok"}`}>{s.status === "error" ? "✕" : "●"} {s.status ?? "ok"}</span>}</td>
                  <td className="num small">{dt(s.last_success_at)}</td>
                  <td className="n">{s.age_h == null ? "–" : `${num(s.age_h, 1)}h`}</td>
                </tr>
              ))}</tbody>
            </table></div>
          )}
        </Section>
        <div>
          <Section title="Budget usage">
            {budgets.length === 0 ? <div className="small muted">No budgets set.</div> : budgets.map((b, k) => {
              const o = obj(b) as { scope?: string; scope_key?: string; period?: string; cap_usd?: number; spent_usd?: number; pct?: number | null; action?: string };
              const p = o.pct ?? (o.cap_usd ? ((o.spent_usd ?? 0) / o.cap_usd) * 100 : 0);
              return (
                <div key={k} style={{ marginBottom: 10 }}>
                  <div className="row between small"><span className="mono">{o.scope}/{o.scope_key} · {o.period}</span><span className="num">{usd(o.spent_usd)} / {usd(o.cap_usd)} ({num(p)}%)</span></div>
                  <Bar value={p} />
                  <div className="small muted">at cap: {o.action ?? "–"}</div>
                </div>
              );
            })}
          </Section>

        </div>
      </div>
    </div>
  );
}
