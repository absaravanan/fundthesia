import { ResourceManager } from "../../components/ResourceManager";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../../api";
import { Empty, Loading, PageHead, Section, Kv } from "../../components/ui";
import { useApp } from "../../context";
import { arr, dt, num, obj, pct, str, usd } from "../../format";
import { useAction, useApi, useInterval } from "../../hooks";
import { RunStatus } from "./Runs";

interface Sched { id: string; name?: string; cron?: string; target?: string; next_fire?: string; last_status?: string; success_rate?: number | null; p95_ms?: number | null; cost_7d?: number; active?: boolean; missed?: number; missed_fires?: number; consecutive_failures?: number }
interface Dead { id: string; source?: string; error?: string; at?: string }

export default function Schedules() {
  const { data, error, reload } = useApi<Sched[]>("/system/schedules");
  const dlq = useApi<Dead[]>("/system/schedules/dlq");
  const { readOnly, isOperator } = useApp();
  const act = useAction();
  const [params, setParams] = useSearchParams();
  const selectedId = params.get("run");
  const selected = useApi<Record<string, unknown>>(selectedId ? `/system/schedules/runs/${encodeURIComponent(selectedId)}` : null);
  const status = str(selected.data?.status);
  useInterval(selected.reload, ["queued", "running", "retrying"].includes(status) ? 2_000 : null);
  useEffect(() => { if (status && !["queued", "running", "retrying"].includes(status)) reload(); }, [status, reload]);
  const [queueing, setQueueing] = useState<string | null>(null);
  const sending = useRef(false);
  const runNow = async (schedule: Sched) => {
    if (sending.current) return;
    sending.current = true; setQueueing(schedule.id);
    try {
      const result = await act(() => api.post<{ run_id: string }>(`/system/schedules/${encodeURIComponent(schedule.id)}/run-now`), `${schedule.name}: queued`);
      if (result) setParams({ run: result.run_id });
    } finally { sending.current = false; setQueueing(null); }
  };
  const run = selected.data;
  const workflowId = str(run?.workflow_run_id ?? obj(run?.result).id);
  const call = async (path: string, msg: string) => { if (await act(() => api.post(path), msg) !== undefined) reload(); };
  return (
    <div>
      <PageHead title="Automations" sub="Recurring research and source updates: schedules, recent activity and failed jobs." />
      <ResourceManager resource="schedules" label="automation" />
      {selectedId && <Section title="Requested run" right={<button className="ghost" onClick={() => setParams({})}>Close run</button>}>
        {!run ? <Loading error={selected.error} /> : <div className="stack"><RunStatus s={status} /><Kv entries={[["Started", dt(str(run.started_at))], ["Finished", dt(str(run.finished_at))], ["Cost", usd(Number(run.cost_usd ?? 0), 4)]]} />
          {run.error ? <div className="error-box" role="alert">{str(run.error)}</div> : null}
          {workflowId && <Link to={`/admin/runs/${encodeURIComponent(workflowId)}`}>View run trace</Link>}
          {["queued", "running", "retrying"].includes(status) && <p className="small muted">This run updates automatically.</p>}</div>}
      </Section>}
      {!data ? <Loading error={error} /> : arr(data).length === 0 ? <Empty>No schedules.</Empty> : (
        <section className="panel table-wrap schedules-table">
          <table>
            <thead><tr><th>Name</th><th>Cron</th><th>Next scheduled run</th><th>Last</th><th className="n">Success 7d</th><th className="n">p95</th><th className="n">Cost 7d</th><th>Health</th><th /></tr></thead>
            <tbody>{arr<Sched>(data).map((s) => {
              const missed = s.missed_fires ?? s.missed ?? 0;
              return (
                <tr key={s.id}>
                  <td><b>{s.name}</b><div className="small muted mono">{s.target}</div></td>
                  <td className="mono small">{s.cron}</td>
                  <td className="num small">{s.active === false ? <span className="muted">paused</span> : dt(s.next_fire)}</td>
                  <td>{s.last_status ? <RunStatus s={s.last_status} /> : "–"}</td>
                  <td className="n">{s.success_rate == null ? "–" : pct(s.success_rate)}</td>
                  <td className="n">{s.p95_ms == null ? "–" : `${num(s.p95_ms)} ms`}</td>
                  <td className="n">{usd(s.cost_7d, 4)}</td>
                  <td>
                    {missed > 0 && <span className="badge bad">⚠ missed fire</span>}{" "}
                    {(s.consecutive_failures ?? 0) > 0 && <span className="badge warn">{s.consecutive_failures} failing</span>}
                    {missed === 0 && !(s.consecutive_failures ?? 0) && <span className="badge ok">✓ ok</span>}
                  </td>
                  <td><div className="row" style={{ flexWrap: "nowrap" }}>
                    <button disabled={readOnly || !isOperator || queueing !== null} title={!isOperator ? "Requires an operator account" : undefined} onClick={() => runNow(s)}>{queueing === s.id ? "Queueing…" : "▶ Run now"}</button>
                    <button disabled={readOnly || !isOperator} title={!isOperator ? "Requires an operator account" : undefined} onClick={() => call(`/system/schedules/${encodeURIComponent(s.id)}/${s.active === false ? "resume" : "pause"}`, `${s.name}: ${s.active === false ? "resumed" : "paused"}`)}>
                      {s.active === false ? "Resume" : "Pause"}</button>
                  </div></td>
                </tr>
              );
            })}</tbody>
          </table>
        </section>
      )}
      <Section title={`Dead-letter queue (${arr(dlq.data).length})`}>
        {!dlq.data ? <Loading error={dlq.error} /> : arr(dlq.data).length === 0 ? <div className="small muted">Empty. Nothing failed permanently.</div> : (
          <table><thead><tr><th>When</th><th>Source</th><th>Error</th></tr></thead>
            <tbody>{arr<Dead>(dlq.data).map((d) => <tr key={d.id}><td className="num small muted">{dt(d.at)}</td><td className="mono small">{d.source}</td><td className="small">{d.error}</td></tr>)}</tbody></table>
        )}
      </Section>
    </div>
  );
}
