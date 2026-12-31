import { useRef, useState } from "react";
import { Check, ChevronDown, Settings2 } from "lucide-react";
import { Link } from "react-router";
import { Menu } from "../components/ui";
import { useApp } from "../context";
import type { WorkspaceSettings } from "../workspace";

type Lens = WorkspaceSettings["audiences"][number];

function LensOptions({ lenses, audience, onSelect, canManage, close }: {
  lenses: Lens[]; audience: string; onSelect: (id: string) => void; canManage: boolean; close: () => void;
}) {
  const [query, setQuery] = useState("");
  const list = useRef<HTMLDivElement>(null);
  const term = query.trim().toLocaleLowerCase();
  const matches = lenses.filter((lens) => `${lens.name} ${lens.description}`.toLocaleLowerCase().includes(term));
  return <>
    <div className="lens-menu-heading">Research focuses</div>
    {lenses.length > 7 && <div className="lens-search"><input autoFocus type="search" aria-label="Search research focuses" placeholder="Find a research focus…" value={query} onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => {
      if (event.key === "ArrowDown") { event.preventDefault(); event.stopPropagation(); list.current?.querySelector<HTMLButtonElement>("button")?.focus(); }
    }} /></div>}
    <div ref={list} className="lens-options">
      {matches.map((lens) => <button type="button" key={lens.id} role="menuitemradio" aria-label={lens.name} aria-checked={audience === lens.id} onClick={() => onSelect(lens.id)}>
        <span className="lens-option-copy"><strong>{lens.name}</strong>{lens.description && <span>{lens.description}</span>}</span>
        {audience === lens.id && <Check size={15} aria-hidden="true" />}
      </button>)}
      {!matches.length && <p className="lens-empty" role="status">No matching research focuses.</p>}
    </div>
    {canManage && <Link className="lens-manage" role="menuitem" to="/workspace/settings" onClick={close}><Settings2 size={14} aria-hidden="true" />Manage research focuses</Link>}
  </>;
}

export function ResearchLens() {
  const { audience, setAudience, configuration, me } = useApp();
  const container = useRef<HTMLDivElement>(null);
  if (!configuration) return null;
  const granted = me?.audiences ?? configuration.me.audiences;
  const lenses = configuration.settings.audiences.filter((lens) => granted.includes(lens.id));
  const selected = lenses.find((lens) => lens.id === audience);
  if (lenses.length < 2) return <div className="research-lens lens-static" title={selected?.description}>
    <span className="lens-caption">Research focus</span><strong>{selected?.name ?? lenses[0]?.name ?? "No lens access"}</strong>
  </div>;
  return <div ref={container} className="research-lens">
    <Menu ariaLabel={`Research focus: ${selected?.name ?? "Choose a focus"}`} title={selected?.description} label={<>
      <span className="lens-caption">Research focus</span><strong>{selected?.name ?? "Choose a focus"}</strong><ChevronDown size={14} aria-hidden="true" />
    </>}>
      {(close) => <LensOptions lenses={lenses} audience={audience} canManage={configuration.permissions.manage_settings} close={close} onSelect={(id) => {
        setAudience(id); close(); container.current?.querySelector<HTMLButtonElement>(":scope > .menu > button")?.focus();
      }} />}
    </Menu>
  </div>;
}
