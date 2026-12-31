import { useEffect, useState } from "react";
import { useApi } from "../../hooks";
import { CitationChip } from "../intel/CitationChip";

interface Quote { id: string; quote: string; source_title?: string; requires_sharing: boolean }

export function EvidenceSelection({ value, onChange, disabled, maxSelection = 50 }: { value: string[]; onChange: (ids: string[]) => void; disabled: boolean; maxSelection?: number }) {
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [retained, setRetained] = useState<Record<string, Quote>>({});
  const { data, error, loading } = useApi<Quote[]>(`/intel/drafts/evidence/search?q=${encodeURIComponent(search)}`);
  useEffect(() => { const timer = setTimeout(() => setSearch(query), 200); return () => clearTimeout(timer); }, [query]);
  useEffect(() => { if (data) setRetained(old => ({ ...old, ...Object.fromEntries(data.map(quote => [quote.id, quote])) })); }, [data]);
  return <details className="stack"><summary>Selected supporting evidence ({value.length})</summary>
    <p className="small muted">Only the chosen quotations support this selection. Your other research and source conversation remain private.</p>
    <label>Find source evidence<input value={query} disabled={disabled} onChange={e => setQuery(e.target.value)} maxLength={300} /></label>
    {error && <p role="alert">{error}</p>}{loading && <p className="small muted">Finding quotations…</p>}
    {value.filter(id => !data?.some(quote => quote.id === id)).map(id => <div key={id} className="row"><label><input type="checkbox" checked disabled={disabled} onChange={() => onChange(value.filter(item => item !== id))} />{retained[id]?.quote ?? "Previously selected source quotation"}</label><CitationChip ev={id} /></div>)}
    {(data ?? []).map(quote => <label key={quote.id} className="row" style={{ alignItems: "start" }}><input type="checkbox" disabled={disabled || (!value.includes(quote.id) && value.length >= maxSelection)} checked={value.includes(quote.id)} onChange={e => onChange(e.target.checked ? [...value, quote.id] : value.filter(id => id !== quote.id))} /><span className="small"><strong>{quote.source_title ?? "Source quotation"}</strong>{quote.requires_sharing && <span className="badge">Private source</span>}<span style={{ display: "block" }}>{quote.quote.slice(0, 700)}{quote.quote.length > 700 ? "…" : ""}</span><CitationChip ev={quote.id} /></span></label>)}
  </details>;
}
