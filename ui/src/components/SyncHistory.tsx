import { Empty, Loading } from "./ui";
import { dt, num } from "../format";
import { useApi } from "../hooks";

interface SyncRunT {
  id: string; trigger: string; status: string; started_at: string; finished_at?: string | null; duration_s?: number | null;
  records?: number | null; new?: number | null; updated?: number | null; dead_lettered?: number | null;
  window_covered?: boolean | null; oldest_seen_at?: string | null; error?: string | null;
}

const BADGE: Record<string, string> = { succeeded: "ok", partial: "warn", running: "warn", failed: "bad" };

/** Fetch history for one source connection: scheduled, backfill and manual syncs with counts and errors. */
export function SyncHistory({ connectionId }: { connectionId: string }) {
  const { data, error, reload } = useApi<SyncRunT[]>(`/admin/connectors/${encodeURIComponent(connectionId)}/runs?limit=50`);
  return (
    <section className="stack gap-2" aria-label="Sync history" data-testid="sync-history">
      <div className="row between"><h3 className="font-semibold">Sync history</h3><button onClick={reload}>↻ Refresh</button></div>
      {!data ? <Loading error={error} label="Loading sync history…" /> : data.length === 0 ? <Empty>This connection has not synced yet.</Empty> : (
        <div className="table-wrap"><table>
          <thead><tr><th>Started</th><th>Trigger</th><th>Status</th><th className="n">Fetched</th><th className="n">New</th><th className="n">Updated</th><th>Window</th><th className="n">Duration</th><th>Error</th></tr></thead>
          <tbody>{data.map((r) => (
            <tr key={r.id}>
              <td className="small whitespace-nowrap"><time dateTime={r.started_at}>{dt(r.started_at)}</time></td>
              <td className="small">{r.trigger}</td>
              <td><span className={`badge ${BADGE[r.status] ?? ""}`}>{r.status}</span></td>
              <td className="n">{r.records == null ? "–" : num(r.records)}</td>
              <td className="n">{r.new == null ? "–" : num(r.new)}</td>
              <td className="n">{r.updated == null ? "–" : num(r.updated)}</td>
              <td className="small">{r.window_covered === false ? <span className="badge warn" title={r.oldest_seen_at ? `Oldest item seen: ${r.oldest_seen_at}` : undefined}>not covered</span> : r.window_covered ? "covered" : "–"}</td>
              <td className="n small">{r.duration_s == null ? "–" : `${num(r.duration_s, 1)} s`}</td>
              <td className="small max-w-md">{r.error ?? ""}{r.dead_lettered ? ` (${num(r.dead_lettered)} dead-lettered)` : ""}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </section>
  );
}
