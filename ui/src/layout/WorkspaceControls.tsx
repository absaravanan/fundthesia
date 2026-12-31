import { ResearchLens } from "./ResearchLens";
import { entityHref } from "../workspace";
import { useEffect, useId, useRef, useState } from "react";
import { Bell, History, ChevronsUpDown, LogOut, UserRound, Sun, Moon, Monitor } from "lucide-react";
import { Link, useNavigate } from "react-router";
import { api, friendly } from "../api";
import { TierBadge } from "../components/intel/TierBadge";
import { Menu } from "../components/ui";
import { useApp } from "../context";
import { arr, dt } from "../format";
import { useApi, useInterval, useModalFocus } from "../hooks";

interface SearchRes { entities?: { id: string; kind?: string; name?: string; ticker?: string }[]; conversations?: { id: string; title: string }[]; insights?: { id: string; claim?: string; tier?: string; type?: string }[] }

function SearchPalette({ onClose }: { onClose: () => void }) {
  const { asOf, tokenValue, me, configuration } = useApp();
  const [q, setQ] = useState("");
  const [attempt, setAttempt] = useState(0);
  const term = q.trim();
  const key = JSON.stringify([term, asOf, tokenValue, me?.workspace_id, me?.user_id, me?.role, me?.audiences, attempt]);
  const [response, setResponse] = useState<{ key: string; results: SearchRes; errors: string[] } | null>(null);
  const current = response?.key === key ? response : null;
  const res = current?.results;
  const searching = term.length >= 2 && !current;
  const [active, setActive] = useState(0);
  const listId = useId();
  const nav = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const dialog = useRef<HTMLDivElement>(null);
  useModalFocus(dialog, true, onClose);
  useEffect(() => {
    setActive(0);
    if (term.length < 2) return;
    let live = true;
    const timer = setTimeout(async () => {
      const [research, chats] = await Promise.allSettled([
        api.get<SearchRes>(`/intel/search?q=${encodeURIComponent(term)}`),
        api.get<{ id: string; title: string }[]>(`/conversations?q=${encodeURIComponent(term)}`),
      ]);
      if (!live) return;
      const errors: string[] = [];
      if (research.status === "rejected") errors.push(`Research search failed. ${friendly(research.reason)}`);
      if (chats.status === "rejected") errors.push(`Chat search failed. ${friendly(chats.reason)}`);
      setResponse({ key, errors, results: { ...(research.status === "fulfilled" ? research.value : {}),
        conversations: chats.status === "fulfilled" ? chats.value : [] } });
    }, 180);
    return () => { live = false; clearTimeout(timer); };
  }, [key, term]);
  const items: { href: string; node: React.JSX.Element }[] = [
    ...arr<NonNullable<SearchRes["conversations"]>[number]>(res?.conversations).map((c) => ({ href: `/intel/ask/${encodeURIComponent(c.id)}`, node: <><span className="badge">Chat</span>{c.title}</> })),
    ...arr<NonNullable<SearchRes["entities"]>[number]>(res?.entities).map((e) => ({ href: entityHref(configuration, e) ?? `/intel?entity=${encodeURIComponent(e.id)}`,
      node: <><span className="badge">{e.kind}</span> {e.name ?? e.id} {e.ticker && <span className="chip">{e.ticker}</span>}</> })),
    ...arr<NonNullable<SearchRes["insights"]>[number]>(res?.insights).map((i) => ({ href: `/intel/insight/${encodeURIComponent(i.id)}`,
      node: <><TierBadge tier={i.tier} /> <span className="grow">{i.claim}</span></> })),
  ];
  useEffect(() => { dialog.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({ block: "nearest" }); }, [active, current]);
  const go = (href: string) => { onClose(); nav(href); };
  return (
    <>
      <div className="drawer-overlay" onClick={onClose} />
      <div ref={dialog} className="palette" role="dialog" aria-modal="true" aria-label="Search" data-modal-open
        onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); } }}>
        <input ref={input} role="combobox" aria-autocomplete="list" aria-controls={listId} aria-expanded="true"
          aria-activedescendant={items[active] ? `${listId}-${active}` : undefined}
          value={q} onChange={(e) => { setQ(e.target.value); setActive(0); }} placeholder="Search findings, directory and chats…" aria-label="Search"
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.max(0, Math.min(a + 1, items.length - 1))); }
            else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
            else if (e.key === "Enter") { e.preventDefault(); if (items[active]) go(items[active].href); }
          }} />
        {current && current.errors.length > 0 && <div role="alert" className="small p-3">{current.errors.join(" ")} <button onClick={() => { setAttempt((n) => n + 1); input.current?.focus(); }}>Retry search</button></div>}
        {searching && <div role="status" className="small muted p-3">Searching…</div>}
        <ul id={listId} role="listbox" aria-label="Search results" aria-busy={searching}>
          {term.length < 2 && <li className="small muted" style={{ padding: 8 }}>Type at least 2 characters. ↑↓ to move, Enter to open, Esc to close.</li>}
          {current && !current.errors.length && items.length === 0 && <li className="small muted" style={{ padding: 8 }}>No matches.</li>}
          {items.map((it, i) => (
            <li id={`${listId}-${i}`} key={it.href + i} className={i === active ? "active" : ""} role="option" aria-selected={i === active} onMouseEnter={() => setActive(i)}>
              <Link to={it.href} onFocus={() => setActive(i)} onClick={onClose}>{it.node}</Link>
            </li>
          ))}
        </ul>
      </div>
    </>
  );
}

function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  const p = (n: number) => String(n).padStart(2, "0");
  const seconds = d.getSeconds() || d.getMilliseconds() ? `:${p(d.getSeconds())}` : "";
  const milliseconds = d.getMilliseconds() ? `.${String(d.getMilliseconds()).padStart(3, "0")}` : "";
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}${seconds}${milliseconds}`;
}

export function TopBar() {
  const { asOf, setAsOf, configuration } = useApp();
  const [search, setSearch] = useState(false);
  const [dateError, setDateError] = useState("");
  const [historyOpen, setHistoryOpen] = useState(Boolean(asOf));
  const history = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const outside = (event: MouseEvent) => { if (history.current && !history.current.contains(event.target as Node)) setHistoryOpen(false); };
    document.addEventListener("mousedown", outside);
    return () => document.removeEventListener("mousedown", outside);
  }, []);
  const inbox = useApi<{ unread: number }>("/notifications?limit=1");
  useInterval(inbox.reload, 60_000);
  useEffect(() => { window.addEventListener("fi:notifications", inbox.reload); return () => window.removeEventListener("fi:notifications", inbox.reload); }, [inbox.reload]);

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      const typing = t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
      if ((e.key === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing && !document.querySelector("[data-modal-open]"))) {
        e.preventDefault(); setSearch(true);
      }
    };
    const open = () => setSearch(true);
    window.addEventListener("fi:search", open);
    window.addEventListener("keydown", h);
    return () => { window.removeEventListener("keydown", h); window.removeEventListener("fi:search", open); };
  }, []);

  const n = inbox.data?.unread ?? 0;
  return (
    <div className="topbar">
      <Link to="/intel" className="logo">{configuration?.workspace.name ?? "Fundthesia"}</Link>
      <ResearchLens />
      <span className="grow" />
      <Link to="/intel/inbox" className="btn" style={{ color: "var(--fg)" }} aria-label={`Notifications: ${n} unread notifications`}>
        <Bell size={15} aria-hidden="true" /> <span className="num">{n}</span>
      </Link>
      <details className="replay-menu" ref={history} open={historyOpen} onToggle={(event) => setHistoryOpen(event.currentTarget.open)} onKeyDown={(event) => {
        if (event.key === "Escape" && historyOpen) { event.preventDefault(); event.stopPropagation(); setHistoryOpen(false); history.current?.querySelector("summary")?.focus(); }
      }}><summary><History size={15} aria-hidden="true" />{asOf ? "Replay active" : "View as of…"}</summary><form className="row small replay-controls" style={{ gap: 4, color: asOf ? "var(--replay)" : "var(--muted)" }} title="As-of: replay what was known at this time" onSubmit={(event) => {
        event.preventDefault();
        const value = String(new FormData(event.currentTarget).get("replayAt") ?? "");
        const date = value ? new Date(value) : null;
        if (date && Number.isNaN(date.getTime())) { setDateError("Choose a valid replay date and time."); return; }
        setDateError(""); setAsOf(date?.toISOString() ?? null); setHistoryOpen(false);
      }}>
        <label className="replay-label" htmlFor="replay-cutoff">View research as of</label>
        <input id="replay-cutoff" key={asOf ?? "live"} name="replayAt" type="datetime-local" step="any" defaultValue={toLocalInput(asOf)} aria-label="As-of date and time (replay mode)" />
        <button type="submit">{asOf ? "Apply" : "Replay"}</button>
        {asOf && <button type="button" className="ghost" onClick={() => { setAsOf(null); setDateError(""); }} aria-label="Exit replay">✕</button>}
        {dateError && <span role="alert">{dateError}</span>}
      </form></details>

      {search && <SearchPalette onClose={() => setSearch(false)} />}
    </div>
  );
}

export function ReplayBar() {
  const { asOf, setAsOf } = useApp();
  if (!asOf) return null;
  return (
    <div className="replay-bar" role="status">
      ⟲ Replay as of {dt(asOf)} — every page shows only what was known then.
      <button onClick={() => setAsOf(null)}>Back to live</button>
    </div>
  );
}

export function Toasts() {
  const { toasts } = useApp();
  return (
    <div className="toasts" aria-live="polite">
      {toasts.map((t) => <div key={t.id} className={`toast ${t.kind}`} role={t.kind === "error" ? "alert" : "status"}>{t.text}</div>)}
    </div>
  );
}

export function AccountMenu({ compact = false }: { compact?: boolean }) {
  const { me, tokenValue, setToken, themeMode, setThemeMode } = useApp();
  const [custom, setCustom] = useState("");
  const nav = useNavigate();
  return <Menu up ariaLabel="Account menu" label={<><span className="account-avatar" aria-hidden="true"><UserRound size={15} /></span><span className={`account-identity ${compact ? "account-compact" : ""}`}><strong>{me?.user_id ?? "Account"}</strong><span>{me?.read_only ? "Read-only" : me?.role ?? "Sign in"}</span></span>{!compact && <ChevronsUpDown size={14} aria-hidden="true" />}</>}>
    {(close) => <div className="stack p-2">
      <Link role="menuitem" className="account-menu-link" to="/login" onClick={close}><UserRound size={14} />Account & sign in</Link>
      <Link role="menuitem" className="account-menu-link" to="/intel/preferences" onClick={close}>Personal preferences</Link>
      <div className="account-appearance" role="group" aria-label="Appearance"><span className="label">Appearance</span><div className="appearance-options">
        {([ ["light", "Light", Sun], ["dark", "Dark", Moon], ["system", "System", Monitor] ] as const).map(([mode, label, Icon]) => <button key={mode} role="menuitemradio" aria-checked={themeMode === mode} onClick={() => setThemeMode(mode)}><Icon size={15} aria-hidden="true" />{label}</button>)}
      </div></div>
      <details className="account-advanced"><summary>Developer access</summary><div className="stack">
      {["demo", "reviewer"].map((t) => <button key={t} aria-pressed={tokenValue === t} onClick={() => { setToken(t); close(); }}>{t}{t === "reviewer" ? " (read-only)" : ""}</button>)}
      <form className="stack" onSubmit={(e) => { e.preventDefault(); if (custom.trim()) { setToken(custom.trim()); setCustom(""); close(); } }}>
        <input type="password" placeholder="Other token" value={custom} onChange={(e) => setCustom(e.target.value)} aria-label="Custom token" /><button type="submit">Use token</button>
      </form></div></details>
      <button role="menuitem" className="account-signout" onClick={async () => { try { await api.post("/auth/logout"); } finally { setToken("signed-out"); close(); nav("/login"); } }}><LogOut size={14} />Sign out</button>
    </div>}
  </Menu>;
}
