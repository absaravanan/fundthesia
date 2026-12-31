import { WorkflowLauncher } from "../../components/admin/WorkflowLauncher";
import { SelectField, SelectOption } from "../../components/SelectField";
import { useEffect, useRef } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { statusClass } from "../../components/intel/RunTrace";
import { Empty, Loading, PageHead } from "../../components/ui";
import { arr, dt, str, usd } from "../../format";
import { useApi, useInterval } from "../../hooks";

interface RunRow { id: string; preset?: string; status?: string; cost_usd?: number; fingerprint?: string; started_at?: string; created_at?: string; finished_at?: string; as_of?: string }

export function RunStatus({ s }: { s?: string }) {
  const c = statusClass(s);
  const cls = c === "s-ok" ? "ok" : c === "s-bad" ? "bad" : c === "s-run" ? "warn" : "";
  const icon = c === "s-ok" ? "✓" : c === "s-bad" ? "✕" : c === "s-run" ? "◌" : "·";
  return <span className={`badge ${cls}`}>{icon} {s ?? "?"}</span>;
}

export default function Runs() {
  const location = useLocation();
  const runBase = location.pathname.startsWith("/intel/") ? "/intel/runs" : "/admin/runs";
  const [params, setParams] = useSearchParams();
  const preset = params.get("preset") ?? "";
  const requestedOffset = Number(params.get("offset") ?? "0");
  const offset = Number.isSafeInteger(requestedOffset) && requestedOffset >= 0 ? Math.floor(requestedOffset / 50) * 50 : 0;
  const { data, error, errorStatus, reload } = useApi<RunRow[]>(`/system/runs?limit=51&offset=${offset}${preset ? `&preset=${encodeURIComponent(preset)}&exact=true` : ""}`);
  const choices = useApi<string[]>("/system/runs/presets");
  const rows = arr<RunRow>(data);
  const recovering = useRef(false);
  if (data != null) recovering.current = rows.some((r) => statusClass(r.status) === "s-run" || r.status === "queued");
  if (errorStatus && [400, 401, 403, 404, 422].includes(errorStatus)) recovering.current = false;
  useInterval(reload, recovering.current ? 10_000 : null);
  useEffect(() => {
    if (data && !rows.length && offset) setParams((previous) => { const next = new URLSearchParams(previous); next.delete("offset"); return next; }, { replace: true });
  }, [data, offset, setParams]);
  const presets = Array.from(new Set([...arr<string>(choices.data), ...rows.map((r) => r.preset ?? ""), preset])).filter(Boolean).sort();
  const shown = rows.slice(0, 50);
  const page = (next: number) => setParams((previous) => { const query = new URLSearchParams(previous); if (next) query.set("offset", String(next)); else query.delete("offset"); return query; });
  return (
    <div>
      <PageHead title="Workflow runs" sub="See research workflow progress, inspect steps, and recover interrupted work." right={<button onClick={() => { reload(); choices.reload(); }}>↻ Refresh</button>} />
      <WorkflowLauncher />
      <div className="filters"><SelectField value={preset} onValueChange={selectedValue => { const value = selectedValue; setParams((previous) => { const next = new URLSearchParams(previous); if (value) next.set("preset", value); else next.delete("preset"); next.delete("offset"); return next; }); }} aria-label="Preset"><SelectOption value="">all presets</SelectOption>{presets.map((p) => <SelectOption key={p}>{p}</SelectOption>)}</SelectField></div>
      {choices.error && <p role="alert" className="small muted">Some preset choices could not be loaded. <button onClick={choices.reload}>Retry preset choices</button></p>}
      {!data ? <Loading error={error} /> : shown.length === 0 ? <Empty>{preset ? "No runs match this preset." : "No runs."}</Empty> : (
        <section className="panel table-wrap">
          <table><thead><tr><th>Run</th><th>Preset</th><th>Status</th><th>Started</th><th className="n">Cost</th><th>Fingerprint</th></tr></thead>
            <tbody>{shown.map((r) => (
              <tr key={r.id}>
                <td><Link to={`${runBase}/${encodeURIComponent(r.id)}`} state={{ from: location.pathname + location.search }} className="mono">{r.id}</Link></td>
                <td>{r.preset}</td><td><RunStatus s={r.status} /></td>
                <td className="num small muted">{dt(r.started_at ?? r.created_at)}</td>
                <td className="n">{usd(r.cost_usd, 4)}</td>
                <td><code>{str(r.fingerprint).slice(0, 12)}</code></td>
              </tr>
            ))}</tbody></table>
        </section>
      )}
      {data && (offset > 0 || rows.length > 50) && <div className="row mt-3"><button disabled={!offset} onClick={() => page(Math.max(0, offset - 50))}>Previous</button><span className="small muted">Page {offset / 50 + 1}</span><button disabled={rows.length <= 50} onClick={() => page(offset + 50)}>Next</button></div>}
    </div>
  );
}
