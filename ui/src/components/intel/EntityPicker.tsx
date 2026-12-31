import { useState } from "react";
import { ChevronDown, Search, X } from "lucide-react";

/** A bounded, searchable entity chooser for research drafts. */
export function EntityPicker({ options, value, onChange, disabled }: {
  options: { id: string; name: string }[];
  value: string[];
  onChange: (ids: string[]) => void;
  disabled?: boolean;
}) {
  const [query, setQuery] = useState("");
  const matches = options.filter((entity) => `${entity.name} ${entity.id}`.toLowerCase().includes(query.trim().toLowerCase()));
  const toggle = (id: string) => onChange(value.includes(id) ? value.filter((v) => v !== id) : [...value, id]);
  return <div className="entity-picker" role="group" aria-label="Related entities">
    {value.length > 0 && <div className="entity-selections">{value.map((id) => <button key={id} type="button" disabled={disabled} onClick={() => toggle(id)} aria-label={`Remove ${options.find((entity) => entity.id === id)?.name ?? id}`}>
      {options.find((entity) => entity.id === id)?.name ?? id}<X size={12} aria-hidden="true" />
    </button>)}</div>}
    <details>
      <summary aria-disabled={disabled} onClick={(event) => { if (disabled) event.preventDefault(); }}>Select related entities{value.length > 0 && <span className="muted">{value.length} selected</span>}<ChevronDown size={14} aria-hidden="true" /></summary>
      <div className="entity-search"><Search size={14} aria-hidden="true" /><input aria-label="Search related entities" placeholder="Search by name…" value={query} onChange={(event) => setQuery(event.target.value)} disabled={disabled} /></div>
      <div className="entity-options">{matches.length ? matches.map((entity) => <label key={entity.id} className="row"><input type="checkbox" checked={value.includes(entity.id)} onChange={() => toggle(entity.id)} disabled={disabled} /><span>{entity.name}</span></label>) : <p className="small muted">No matching entities.</p>}</div>
    </details>
  </div>;
}
