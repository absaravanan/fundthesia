import { Fragment, type ReactNode } from "react";
import { useSearchParams } from "react-router";

/** Opens the single app-wide EvidenceDrawer by setting `?ev=` (deep-linkable). */
export function useOpenEvidence() {
  const [, setParams] = useSearchParams();
  return (ev: string) => setParams((p) => { const n = new URLSearchParams(p); n.set("ev", ev); return n; });
}

export function CitationChip({ ev }: { ev: string }) {
  const open = useOpenEvidence();
  return (
    <button type="button" className="cite" onClick={() => open(ev)} aria-label={`Open evidence ${ev}`} title="Open source evidence">
      [{ev}]
    </button>
  );
}

export const CITE_RE = /\[((?:ev-[A-Za-z0-9_.:-]+)(?:\s*[,;]\s*ev-[A-Za-z0-9_.:-]+)*)\]/g;

/** Plain text with `[ev-…]` markers rendered as citation chips. */
export function CitedText({ text }: { text?: unknown }) {
  const s = typeof text === "string" ? text : text == null ? "" : String(text);
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of s.matchAll(CITE_RE)) {
    const i = m.index ?? 0;
    if (i > last) out.push(s.slice(last, i));
    m[1].split(/\s*[,;]\s*/).forEach((ev) => out.push(<CitationChip key={`${i}-${ev}`} ev={ev} />));
    last = i + m[0].length;
  }
  if (last < s.length) out.push(s.slice(last));
  return <>{out.map((x, k) => <Fragment key={k}>{x}</Fragment>)}</>;
}
