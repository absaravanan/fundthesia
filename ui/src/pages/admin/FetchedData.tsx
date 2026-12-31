import { useState } from "react";
import { Empty, Loading, PageHead } from "../../components/ui";
import { ItemData } from "../../components/intel/StepUnits";
import { dt, num } from "../../format";
import { useApi } from "../../hooks";

interface StreamT { stream: string; items: number; raw: number; no_text: number; last_fetched_at?: string | null; latest_published_at?: string | null }
interface ConnT { connection_id: string; name: string; items: number; streams: StreamT[] }
interface SourceT { connector_type: string; items: number; connections: ConnT[] }
interface ItemRowT { item_id: string; title?: string | null; url?: string | null; kind?: string; published_at?: string | null; fetched_at: string; text_length: number; entities: number }
interface ItemsT { total: number; limit: number; offset: number; items: ItemRowT[] }
interface Pick { connection: ConnT; stream: StreamT }

const PAGE = 50;

/** Fetched data, organised the way it was collected: source type → connection → stream → items. */
export default function FetchedData() {
  const { data, error } = useApi<SourceT[]>("/admin/fetched");
  const [pick, setPick] = useState<Pick | null>(null);
  return <>
    <PageHead title="Fetched data" sub="Everything the source connections have collected, by source, connection and stream. Open an item for its cleaned text and the raw payload." />
    {!data ? <Loading error={error} /> : !data.length ? <Empty>No items fetched yet. Run a sync or backfill from Source connections.</Empty> : (
      <div className="row" style={{ alignItems: "flex-start", gap: 16, flexWrap: "wrap" }}>
        <nav className="panel stack gap-1 small" style={{ flex: "0 1 320px", minWidth: 260 }} aria-label="Fetched data tree">
          {data.map((s) => (
            <details key={s.connector_type} open={data.length <= 3}>
              <summary><strong>{s.connector_type}</strong> <span className="muted">· {num(s.items)}</span></summary>
              <div style={{ paddingLeft: 14 }}>
                {s.connections.map((c) => (
                  <details key={c.connection_id} open={s.connections.length === 1}>
                    <summary>{c.name} <span className="muted">· {num(c.items)}</span></summary>
                    <ul style={{ listStyle: "none", margin: 0, paddingLeft: 14 }}>
                      {c.streams.map((st) => {
                        const active = pick?.connection.connection_id === c.connection_id && pick.stream.stream === st.stream;
                        return <li key={st.stream}>
                          <button className={active ? "badge ok" : "badge"} aria-pressed={active} onClick={() => setPick({ connection: c, stream: st })}>{st.stream} · {num(st.items)}</button>
                          {st.no_text > 0 && <span className="muted"> {num(st.no_text)} without text</span>}
                        </li>;
                      })}
                    </ul>
                  </details>
                ))}
              </div>
            </details>
          ))}
        </nav>
        <section style={{ flex: "1 1 480px", minWidth: 0 }}>
          {pick ? <StreamItems key={`${pick.connection.connection_id}/${pick.stream.stream}`} pick={pick} /> : <Empty>Choose a stream on the left to see its items.</Empty>}
        </section>
      </div>
    )}
  </>;
}

function StreamItems({ pick }: { pick: Pick }) {
  const [q, setQ] = useState("");
  const [page, setPage] = useState(0);
  const query = new URLSearchParams({ limit: String(PAGE), offset: String(page * PAGE), ...(q.trim() ? { q: q.trim() } : {}) });
  const { data, error, loading } = useApi<ItemsT>(`/admin/fetched/${encodeURIComponent(pick.connection.connection_id)}/${encodeURIComponent(pick.stream.stream)}?${query}`);
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE)) : 1;
  const st = pick.stream;
  return (
    <div className="stack gap-2">
      <div>
        <h2 style={{ margin: 0 }}>{pick.connection.name} · {st.stream}</h2>
        <div className="small muted">{[`${num(st.items)} items`, `${num(st.raw)} raw payloads`, st.last_fetched_at && `last fetched ${dt(st.last_fetched_at)}`, st.latest_published_at && `newest published ${dt(st.latest_published_at)}`].filter(Boolean).join(" · ")}</div>
      </div>
      <input type="search" placeholder="Search titles…" aria-label="Search item titles" value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} />
      {!data ? <Loading error={error} /> : !data.items.length ? <Empty>No items match.</Empty> : (
        <ul className="stack gap-1" style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {data.items.map((i) => <ItemRow key={i.item_id} item={i} />)}
        </ul>
      )}
      {data && (
        <div className="row small" style={{ gap: 8 }}>
          <span className="muted">{num(data.total)} item{data.total === 1 ? "" : "s"}{loading ? " · refreshing…" : ""}</span>
          {pages > 1 && <>
            <button disabled={page === 0} onClick={() => setPage((p) => p - 1)}>← Previous</button>
            <span className="muted">Page {page + 1} of {pages}</span>
            <button disabled={page + 1 >= pages} onClick={() => setPage((p) => p + 1)}>Next →</button>
          </>}
        </div>
      )}
    </div>
  );
}

function ItemRow({ item }: { item: ItemRowT }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="panel small">
      <details onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
        <summary>
          {item.title || item.item_id}
          <span className="muted"> · {[item.kind, item.published_at && dt(item.published_at), item.text_length ? `${num(item.text_length)} chars` : "no text", item.entities ? `${item.entities} linked record${item.entities === 1 ? "" : "s"}` : null].filter(Boolean).join(" · ")}</span>
        </summary>
        {item.url && /^https?:\/\//.test(item.url) && <div><a href={item.url} target="_blank" rel="noreferrer">Open original ↗</a></div>}
        {open && <ItemData itemId={item.item_id} />}
      </details>
    </li>
  );
}
