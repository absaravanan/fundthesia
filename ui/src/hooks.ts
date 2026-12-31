import { useCallback, useEffect, useLayoutEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { useSearchParams } from "react-router";
import { api, ApiError, friendly } from "./api";
import { useApp } from "./context";

export interface Loaded<T> { data: T | null; error: string | null; errorStatus: number | null; loading: boolean; reload: () => void; setData: Dispatch<SetStateAction<T | null>> }

/** List controls survive detail navigation, reload and shared URLs. Preserve unrelated query parameters. */
export function useQueryParam(name: string, fallback = "", replace = false): [string, (value: string) => void] {
  const [params, setParams] = useSearchParams();
  const value = params.get(name) ?? fallback;
  const current = useRef(value); current.current = value;
  const setValue = useCallback((value: string) => {
    if (value === current.current) return;
    current.current = value;
    setParams((previous) => {
      const next = new URLSearchParams(previous);
      if (value === fallback) next.delete(name); else next.set(name, value);
      return next;
    }, { replace });
  }, [name, fallback, replace, setParams]);
  return [value, setValue];
}

/** A detected authority or replay change must not retain local calculation output. */
export function useAuthorityScopeKey(): string {
  const { asOf, tokenValue, me, configuration } = useApp();
  return JSON.stringify([asOf, tokenValue, me?.workspace_id, me?.user_id, me?.role, me?.read_only,
    [...(me?.audiences ?? [])].sort(), [...(me?.permissions ?? [])].sort(),
    configuration?.workspace.id, configuration?.revision, configuration?.catalog_hash]);
}

/** Scope reads to the current workspace, principal authority and historical cutoff. `null` path = skip. */
export function useApi<T = any>(path: string | null): Loaded<T> { // eslint-disable-line @typescript-eslint/no-explicit-any
  const { asOf, tokenValue } = useApp();
  const authority = useAuthorityScopeKey();
  const key = JSON.stringify([path, authority]);
  const [resource, setResource] = useState<{ key: string; data: T | null; error: string | null; errorStatus: number | null; loading: boolean }>({ key: "", data: null, error: null, errorStatus: null, loading: false });
  const [n, setN] = useState(0);
  useEffect(() => { const refresh = () => setN((value) => value + 1); window.addEventListener("fi:resources", refresh); return () => window.removeEventListener("fi:resources", refresh); }, []);
  useEffect(() => {
    if (!path) return;
    let live = true;
    setResource((old) => ({ key, data: old.key === key ? old.data : null, error: null, errorStatus: null, loading: true }));
    api.get<T>(path).then((data) => { if (live) setResource({ key, data, error: null, errorStatus: null, loading: false }); })
      .catch((e) => { if (live) setResource({ key, data: null, error: friendly(e), errorStatus: e instanceof ApiError ? e.status : null, loading: false }); });
    return () => { live = false; };
  }, [path, n, asOf, tokenValue, key]);
  const reload = useCallback(() => setN((x) => x + 1), []);
  const setData = useCallback<Dispatch<SetStateAction<T | null>>>((action) => {
    setResource((old) => old.key !== key ? old : { ...old, data: typeof action === "function" ? (action as (v: T | null) => T | null)(old.data) : action });
  }, [key]);
  const current = Boolean(path) && resource.key === key;
  return { data: current ? resource.data : null, error: current ? resource.error : null, errorStatus: current ? resource.errorStatus : null,
    loading: Boolean(path) && (!current || resource.loading), reload, setData };
}

export function useInterval(fn: () => void, ms: number | null) {
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    if (ms === null) return;
    const t = setInterval(() => ref.current(), ms);
    return () => clearInterval(t);
  }, [ms]);
}

export function isTyping(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null;
  if (!t || !t.tagName) return false;
  const tag = t.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || t.isContentEditable;
}

/** Single-key shortcuts, ignored while typing, with a modifier held, or while a modal is open. */
export function useHotkeys(map: Record<string, (e: KeyboardEvent) => void>, enabled = true) {
  const ref = useRef(map);
  ref.current = map;
  useLayoutEffect(() => {
    if (!enabled) return;
    const h = (e: KeyboardEvent) => {
      if (e.defaultPrevented || isTyping(e) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "Enter" && (e.target as HTMLElement | null)?.closest('a[href], button, summary, [role="button"]')) return;
      if (document.querySelector("[data-modal-open]")) return;
      const f = ref.current[e.key];
      if (f) { e.preventDefault(); f(e); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [enabled]);
}

/** Run a write call with friendly errors (403 reviewer mode etc.) surfaced as a toast. */
export function useAction() {
  const { toast } = useApp();
  return useCallback(async <T,>(fn: () => Promise<T>, ok?: string): Promise<T | undefined> => {
    try {
      const r = await fn();
      if (ok) toast(ok, "ok");
      return r;
    } catch (e) {
      toast(friendly(e), "error");
      return undefined;
    }
  }, [toast]);
}

/** Keyboard focus stays inside an open modal and returns to its opener on close. */
export function useModalFocus(ref: { current: HTMLElement | null }, enabled: boolean, onClose: () => void) {
  const close = useRef(onClose); close.current = onClose;
  useEffect(() => {
    if (!enabled || !ref.current) return;
    const previous = document.activeElement as HTMLElement | null;
    const focusable = () => Array.from(ref.current?.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex="0"]') ?? []).filter((e) => e.getClientRects().length > 0);
    focusable()[0]?.focus();
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close.current(); }
      if (event.key !== "Tab") return;
      const items = focusable(), first = items[0], last = items.at(-1);
      if (!first) return;
      if (!ref.current?.contains(document.activeElement) || (!event.shiftKey && document.activeElement === last)) { event.preventDefault(); first.focus(); }
      else if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
    };
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("keydown", key); if (previous?.isConnected) previous.focus(); };
  }, [ref, enabled]);
}
