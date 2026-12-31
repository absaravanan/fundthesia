import { useState, type ReactNode } from "react";
import { Empty, Loading } from "../ui";
import { dt, num, usd } from "../../format";
import { useApi } from "../../hooks";

interface LlmT { model?: string; prompt?: string; outcome?: string; cache_hit?: boolean; cost_usd?: number; error?: string | null; output?: unknown }
interface UnitT {
  unit_kind: string; unit_id: string; status: string; drop_reason?: string | null; attempts?: number; cost_usd?: number;
  title?: string | null; url?: string | null; source?: string | null; kind?: string | null; published_at?: string | null;
  tier?: string | null; story_status?: string | null; insight_status?: string | null; triage?: { label?: string } | null;
  llm?: LlmT | null; updated_at?: string;
}
interface UnitsT { counts: Record<string, number>; total: number; offset: number; limit: number; units: UnitT[] }

const PAGE = 25;
const STATUS_LABEL: Record<string, string> = { done: "passed", dropped: "dropped", abstained: "no result", failed: "failed", pending: "pending", running: "running" };
const STATUS_BADGE: Record<string, string> = { done: "ok", dropped: "warn", abstained: "warn", failed: "bad" };

function external(url?: string | null) { return !!url && /^https?:\/\//.test(url); }

interface RawT { raw_id: string; stream: string; fetched_at: string; content_hash: string; blob_key?: string | null; size: number; truncated: boolean; error?: string | null; payload: unknown }
interface ItemDetailT {
  unit_kind: "item"; unit_id: string; title?: string | null; url?: string | null; source?: string; stream?: string; kind?: string;
  external_id?: string; published_at?: string | null; fetched_at?: string; entities?: { id: string; name: string }[];
  std_kind?: string | null; std?: unknown; text: string; text_length: number; text_truncated: boolean; raw: RawT | null;
}
interface StoryDetailT { unit_kind: "story"; unit_id: string; title?: string; items: { item_id: string; title?: string | null; url?: string | null; source?: string; published_at?: string | null }[] }

const pre = { whiteSpace: "pre-wrap", margin: 0, maxHeight: 360, overflow: "auto" } as const;

export function ItemData({ itemId }: { itemId: string }) {
  const { data, error } = useApi<ItemDetailT>(`/system/runs/units/item/${encodeURIComponent(itemId)}`);
  if (!data) return <Loading error={error} label="Loading item…" />;
  return (
    <div className="stack gap-2 small" data-testid={`item-data-${itemId}`}>
      <div className="muted">{[data.source, data.stream, data.kind, data.published_at && `published ${dt(data.published_at)}`, data.fetched_at && `fetched ${dt(data.fetched_at)}`].filter(Boolean).join(" · ")}</div>
      {!!data.entities?.length && <div>Linked records: {data.entities.map((e) => e.name).join(", ")}</div>}
      <div>
        <strong>Cleaned text</strong> <span className="muted">({num(data.text_length)} characters{data.text_truncated ? ", first 50,000 shown" : ""})</span>
        {data.text ? <pre className="small" style={pre}>{data.text}</pre> : <div className="muted">No body text: the source returned a title only.</div>}
      </div>
      {data.std != null && (
        <details><summary>Standardised fields ({data.std_kind})</summary><pre className="small" style={pre}>{JSON.stringify(data.std, null, 2)}</pre></details>
      )}
      {data.raw ? (
        <details>
          <summary>Raw payload from source · {num(data.raw.size)} characters{data.raw.truncated ? " (truncated)" : ""}</summary>
          {data.raw.error && <div role="alert">{data.raw.error}</div>}
          <pre className="small" style={pre}>{typeof data.raw.payload === "string" ? data.raw.payload : JSON.stringify(data.raw.payload, null, 2)}</pre>
          <div className="muted">raw {data.raw.raw_id} · sha {data.raw.content_hash.slice(0, 12)}{data.raw.blob_key ? ` · blob ${data.raw.blob_key}` : ""}</div>
        </details>
      ) : <div className="muted">No raw payload recorded for this item.</div>}
    </div>
  );
}

function StoryItems({ storyId }: { storyId: string }) {
  const { data, error } = useApi<StoryDetailT>(`/system/runs/units/story/${encodeURIComponent(storyId)}`);
  if (!data) return <Loading error={error} label="Loading story items…" />;
  return (
    <ul className="stack gap-1 small" style={{ margin: 0, paddingLeft: 16 }}>
      {data.items.map((i) => (
        <li key={i.item_id}><Expand label={i.title || i.item_id} hint={[i.source, i.published_at && dt(i.published_at)].filter(Boolean).join(" · ")}>{() => <ItemData itemId={i.item_id} />}</Expand></li>
      ))}
    </ul>
  );
}

/** A details block that only mounts (and fetches) its content once opened. */
function Expand({ label, hint, children }: { label: string; hint?: string; children: () => ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <details onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>{label}{hint && <span className="muted"> · {hint}</span>}</summary>
      {open && children()}
    </details>
  );
}

/** One step's inputs and outputs: every unit it handled, with status, drop reason and the model's output. */
export function StepUnits({ runId, step }: { runId: string; step: string }) {
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(0);
  const query = new URLSearchParams({ limit: String(PAGE), offset: String(page * PAGE), ...(status ? { status } : {}) });
  const { data, error, loading } = useApi<UnitsT>(`/system/runs/${encodeURIComponent(runId)}/steps/${encodeURIComponent(step)}/units?${query}`);
  if (!data) return <Loading error={error} label="Loading step items…" />;
  const counts = Object.entries(data.counts ?? {});
  const pages = Math.max(1, Math.ceil((data.total ?? 0) / PAGE));
  return (
    <div className="stack gap-2" data-testid={`step-units-${step}`}>
      <div className="row" style={{ gap: 6, flexWrap: "wrap" }} role="group" aria-label={`Filter ${step} items by status`}>
        <button className={status === "" ? "badge ok" : "badge"} onClick={() => { setStatus(""); setPage(0); }}>all {num(counts.reduce((a, [, n]) => a + n, 0))}</button>
        {counts.map(([s, n]) => (
          <button key={s} className={status === s ? `badge ${STATUS_BADGE[s] ?? ""}` : "badge"} onClick={() => { setStatus(s); setPage(0); }}>{STATUS_LABEL[s] ?? s} {num(n)}</button>
        ))}
        {loading && <span className="small muted">Refreshing…</span>}
      </div>
      {data.units.length === 0 ? <Empty>No items recorded for this step in this run.</Empty> : (
        <div className="table-wrap"><table>
          <thead><tr><th>Item</th><th>Status</th><th>Why / output</th><th className="n">Cost</th></tr></thead>
          <tbody>{data.units.map((u) => (
            <tr key={`${u.unit_kind}:${u.unit_id}`}>
              <td className="max-w-md">
                {u.url ? (external(u.url) ? <a href={u.url} target="_blank" rel="noreferrer">{u.title || u.unit_id}</a> : <a href={u.url}>{u.title || u.unit_id}</a>) : <span>{u.title || u.unit_id}</span>}
                <div className="small muted">{[u.unit_kind, u.source, u.published_at && dt(u.published_at), u.tier && `tier ${u.tier}`, u.triage?.label && `triage: ${u.triage.label}`].filter(Boolean).join(" · ")}</div>
                {u.unit_kind === "item" && <div className="small"><Expand label="Text & raw data">{() => <ItemData itemId={u.unit_id} />}</Expand></div>}
                {u.unit_kind === "story" && <div className="small"><Expand label="Items in this story">{() => <StoryItems storyId={u.unit_id} />}</Expand></div>}
              </td>
              <td><span className={`badge ${STATUS_BADGE[u.status] ?? ""}`}>{STATUS_LABEL[u.status] ?? u.status}</span></td>
              <td className="small max-w-md">
                {u.drop_reason && <div>{u.drop_reason}</div>}
                {u.llm && (
                  <details>
                    <summary>{u.llm.model} · {u.llm.outcome}{u.llm.cache_hit ? " · cached" : ""}</summary>
                    {u.llm.error && <div role="alert">{u.llm.error}</div>}
                    {u.llm.output != null && <pre className="small" style={{ whiteSpace: "pre-wrap", margin: 0 }}>{typeof u.llm.output === "string" ? u.llm.output : JSON.stringify(u.llm.output, null, 2)}</pre>}
                  </details>
                )}
                {!u.drop_reason && !u.llm && <span className="muted">–</span>}
              </td>
              <td className="n small">{u.cost_usd ? usd(u.cost_usd, 4) : "–"}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
      {pages > 1 && (
        <div className="row small" style={{ gap: 8 }}>
          <button disabled={page === 0} onClick={() => setPage((p) => p - 1)}>← Previous</button>
          <span className="muted">Page {page + 1} of {pages}</span>
          <button disabled={page + 1 >= pages} onClick={() => setPage((p) => p + 1)}>Next →</button>
        </div>
      )}
    </div>
  );
}
