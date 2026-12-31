import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

export function Loading({ error, label = "Loading…" }: { error?: string | null; label?: string }) {
  return error ? <ErrorBox error={error} /> : <div className="loading-state" role="status"><span className="loading-spinner" aria-hidden="true" />{label}</div>;
}

export function ErrorBox({ error }: { error: string }) {
  return <div className="error-box" role="alert"><b>⚠ Could not load.</b> {error}</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Section({ title, right, children, className = "" }: { title: ReactNode; right?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`panel ${className}`}>
      <div className="row between" style={{ marginBottom: 8 }}><h3 className="label">{title}</h3>{right}</div>
      {children}
    </section>
  );
}

/** Native table semantics with an explicit keyboard entry point for wide results. */
export function TableRegion({ label, children }: { label: string; children: ReactNode }) {
  return <div className="table-region" role="region" aria-label={label} tabIndex={0}>{children}</div>;
}

export function PageHead({ title, sub, right }: { title: ReactNode; sub?: ReactNode; right?: ReactNode }) {
  return (
    <div className="page-head">
      <div><h1 className="page">{title}</h1>{sub && <div className="subtitle">{sub}</div>}</div>
      {right}
    </div>
  );
}

/** Small popover menu; closes on outside click and Esc. */
export function Menu({ label, children, up = false, title, ariaLabel }: { label: ReactNode; children: (close: () => void) => ReactNode; up?: boolean; title?: string; ariaLabel?: string }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!open) return;
    const place = () => {
      const panel = popup.current;
      const trigger = ref.current?.querySelector<HTMLButtonElement>(":scope > button");
      if (!panel || !trigger || !panel.getBoundingClientRect().width || getComputedStyle(panel).position === "fixed") return;
      panel.style.removeProperty("--menu-shift");
      const bounds = panel.getBoundingClientRect();
      const anchor = trigger.getBoundingClientRect();
      const shift = bounds.right > innerWidth - 16 ? innerWidth - 16 - bounds.right : bounds.left < 16 ? 16 - bounds.left : 0;
      panel.style.setProperty("--menu-shift", `${shift}px`);
      const above = anchor.top - 16, below = innerHeight - anchor.bottom - 16;
      const placeAbove = up ? above >= Math.min(panel.scrollHeight, 160) : panel.scrollHeight > below && above > below;
      panel.style.top = placeAbove ? "auto" : "calc(100% + 6px)";
      panel.style.bottom = placeAbove ? "calc(100% + 6px)" : "auto";
      panel.style.maxHeight = `${Math.max(80, (placeAbove ? above : below) - 6)}px`;
    };
    place();
    window.addEventListener("resize", place);
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(place);
    if (popup.current) observer?.observe(popup.current);
    return () => { window.removeEventListener("resize", place); observer?.disconnect(); };
  }, [open, up]);
  useEffect(() => {
    if (!open) return;
    const h = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); ref.current?.querySelector<HTMLButtonElement>(":scope > button")?.focus(); } };
    document.addEventListener("mousedown", h);
    document.addEventListener("keydown", k);
    return () => { document.removeEventListener("mousedown", h); document.removeEventListener("keydown", k); };
  }, [open]);
  return (
    <div className="menu" ref={ref} onKeyDown={(event) => {
      if (open && event.key === "Escape") {
        event.preventDefault(); event.stopPropagation(); setOpen(false);
        ref.current?.querySelector<HTMLButtonElement>(":scope > button")?.focus();
      }
    }}>
      <button type="button" aria-haspopup="menu" aria-expanded={open} aria-label={ariaLabel} title={title} onClick={() => setOpen((o) => !o)} onKeyDown={(event) => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault(); setOpen(true);
          requestAnimationFrame(() => {
            const items = Array.from(ref.current?.querySelectorAll<HTMLElement>('[role="menu"] a[href],[role="menu"] button:not([disabled]),[role="menu"] summary') ?? []).filter((item) => item.getClientRects().length > 0);
            if (items?.length) items[event.key === "ArrowUp" ? items.length - 1 : 0]?.focus();
          });
        }
      }}>{label}</button>
      {open && <div ref={popup} className={`menu-pop ${up ? "up" : ""}`} role="menu" onKeyDown={(event) => {
        if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key) || ["INPUT", "TEXTAREA", "SELECT"].includes((event.target as HTMLElement).tagName)) return;
        const items = Array.from(event.currentTarget.querySelectorAll<HTMLElement>('a[href],button:not([disabled]),summary')).filter((item) => item.getClientRects().length > 0);
        if (!items.length) return;
        event.preventDefault();
        const index = items.indexOf(document.activeElement as HTMLElement);
        const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1 : (index + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        items[next]?.focus();
      }}>{children(() => { setOpen(false); ref.current?.querySelector<HTMLButtonElement>(":scope > button")?.focus(); })}</div>}
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: [T, ReactNode][]; value: T; onChange: (t: T) => void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map(([k, l]) => (
        <button key={k} role="tab" aria-selected={k === value} onClick={() => onChange(k)}>{l}</button>
      ))}
    </div>
  );
}

export function Bar({ value, warnAt = 80, badAt = 100 }: { value: number | null | undefined; warnAt?: number; badAt?: number }) {
  const v = Math.max(0, Math.min(100, Number(value) || 0));
  const cls = (Number(value) || 0) >= badAt ? "bad" : (Number(value) || 0) >= warnAt ? "warn" : "";
  return <div className={`bar ${cls}`} role="meter" aria-valuenow={v} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${v}%` }} /></div>;
}

/** Sortable table header cell. */
export function SortTh<K extends string>({ k, label, sort, setSort, numeric }: {
  k: K; label: string; sort: { key: K; dir: 1 | -1 }; setSort: (s: { key: K; dir: 1 | -1 }) => void; numeric?: boolean;
}) {
  const active = sort.key === k;
  return (
    <th className={numeric ? "n" : ""} aria-sort={active ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
      <button className="sort" onClick={() => setSort({ key: k, dir: active ? (sort.dir === 1 ? -1 : 1) : -1 })}>
        {label} {active ? (sort.dir === 1 ? "↑" : "↓") : ""}
      </button>
    </th>
  );
}

export function Copy({ text, label = "copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button type="button" onClick={() => {
      navigator.clipboard?.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500); }).catch(() => undefined);
    }} aria-label={`Copy ${label}`}>{done ? "copied ✓" : label}</button>
  );
}

export function Kv({ entries }: { entries: [string, ReactNode][] }) {
  const rows = entries.filter(([, v]) => v !== null && v !== undefined && v !== "" && v !== false);
  if (!rows.length) return null;
  return <dl className="kv">{rows.map(([k, v]) => [<dt key={`k-${k}`}>{k}</dt>, <dd key={`v-${k}`}>{v}</dd>])}</dl>;
}
