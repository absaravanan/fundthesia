import { useEffect, useRef } from "react";
import { useSearchParams } from "react-router";
import type { Evidence, LineageNode } from "../../api";
import { day, dt, str } from "../../format";
import { useApi } from "../../hooks";
import { Kv, Loading } from "../ui";

function Lineage({ node, depth = 0 }: { node?: LineageNode | null; depth?: number }) {
  if (!node) return null;
  return (
    <ul className="lineage" style={depth === 0 ? { borderLeft: 0, paddingLeft: 0 } : undefined}>
      <li>
        <span className="mono">{node.id ?? "?"}</span>{" "}
        <span className="muted">{[node.kind, node.producer].filter(Boolean).join(" · ")}{node.missing ? " · missing" : ""}{node.unavailable ? " · unavailable at this time" : ""}{node.truncated ? " · …" : ""}</span>
        {node.item && <div className="small">↳ item {node.item.url ? <a href={node.item.url} target="_blank" rel="noreferrer">{node.item.title || node.item.item_id}</a> : (node.item.title || node.item.item_id)}</div>}
        {node.raw && <div className="small muted">↳ raw {node.raw.raw_id} · fetched {dt(node.raw.fetched_at)} · <span className="mono">{str(node.raw.content_hash).slice(0, 12)}</span></div>}
        {(node.inputs ?? []).map((c, k) => <Lineage key={k} node={c} depth={depth + 1} />)}
      </li>
    </ul>
  );
}

function valueText(e: Evidence): string {
  if (typeof e.value === "string") return e.value;
  if (e.value == null) return "";
  return `${str(e.value)}${e.unit ? ` ${e.unit}` : ""}`;
}

/** The one evidence drawer for the whole app. Opened by `?ev=<id>`; Esc closes; focus is trapped while open. */
export function EvidenceDrawer() {
  const [params, setParams] = useSearchParams();
  const ev = params.get("ev");
  const { data, error } = useApi<Evidence>(ev ? `/intel/evidence/${encodeURIComponent(ev)}` : null);
  const ref = useRef<HTMLDivElement>(null);
  const prev = useRef<Element | null>(null);

  const close = () => setParams((p) => { const n = new URLSearchParams(p); n.delete("ev"); return n; });

  useEffect(() => {
    if (!ev) return;
    prev.current = document.activeElement;
    ref.current?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); close(); return; }
      if (e.key !== "Tab" || !ref.current) return;
      const f = Array.from(ref.current.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"]), summary'));
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      else if (!ref.current.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      (prev.current as HTMLElement | null)?.focus?.();
    };
  }, [ev]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!ev) return null;
  const e = data && data.id === ev ? data : null;
  const lin = e?.lineage && "tree" in e.lineage ? (e.lineage as { tree?: LineageNode }).tree : (e?.lineage as LineageNode | null | undefined);
  const src = e?.source;
  const url = src?.url || e?.url;
  return (
    <>
      <div className="drawer-overlay" onClick={close} />
      <div className="drawer" role="dialog" aria-modal="true" aria-label={`Evidence ${ev}`} ref={ref} data-modal-open>
        <div className="row between drawer-header">
          <div className="evidence-heading"><h2>Evidence</h2><span className="mono muted small">{ev}</span></div>
          <button style={{ flexShrink: 0 }} data-autofocus onClick={close} aria-label="Close evidence drawer">✕ Esc</button>
        </div>
        {!e ? <Loading error={error} /> : (
          <div className="stack">
            {src ? (
              <div>
                <div style={{ fontWeight: 600 }}>{src.title || url || "Source"}</div>
                <div className="small muted">{[src.kind, src.connector].filter(Boolean).join(" · ")}</div>
              </div>
            ) : e.source_missing ? <div className="banner warning" role="status">{e.context ? "Original source item is unavailable. Showing the saved source context captured with this evidence." : "Original source item is unavailable. Showing retained historical evidence; source text cannot be reverified until recovered."}</div> : e.source_unavailable ? <div className="banner warning" role="status">The original source version is unavailable at this time. Showing retained evidence instead of the refreshed source.</div> : <div className="small muted">No stored source item (derived evidence).</div>}
            <Kv entries={[
              ["kind", e.kind],
              ["published", day(src?.published_at || e.published_at)],
              ["available", dt(src?.available_at || e.available_at)],
              ["producer", e.producer],
            ]} />
            <div>
              <div className="label" style={{ marginBottom: 4 }}>{e.context ? "Quote in context" : "Value"}</div>
              {e.context ? (
                <div className="quote-ctx" data-testid="ev-context">
                  {e.context.before ? `…${e.context.before}` : ""}<mark>{e.context.match}</mark>{e.context.after ? `${e.context.after}…` : ""}
                </div>
              ) : (
                <div className="quote-ctx">{e.kind === "quote" ? <mark>{valueText(e)}</mark> : valueText(e) || "–"}</div>
              )}
              {e.kind === "quote" && !e.context && <div className="small muted">Source context is unavailable; showing the stored quote only.</div>}
            </div>
            {url && <a href={url} target="_blank" rel="noreferrer">Open source ↗</a>}
            {lin && (
              <div>
                <div className="label" style={{ marginBottom: 4 }}>Lineage (claim ← normalised ← raw)</div>
                <Lineage node={lin} />
              </div>
            )}
          </div>
        )}
      </div>
    </>
  );
}
