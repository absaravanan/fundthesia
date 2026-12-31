import { appPath, appRoute } from "./appPath";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import { sharedView } from "./sharedView";
import { api, ApiError, friendly, setApiAsOf, type Audience } from "./api";
import { audienceInfo, routeWorkspace, workspaceHref, type WorkspaceSummary, type WorkspaceConfiguration } from "./workspace";
import { readPreference as load, writePreference as save } from "./preferences";

export interface Me { workspace_id?: string; user_id?: string; role?: string; audiences?: string[]; read_only?: boolean; permissions?: string[] }
export interface ToastT { id: number; text: string; kind: "ok" | "error" | "info" }

export interface AppState {
  audience: Audience; setAudience: (a: Audience) => void;
  asOf: string | null; setAsOf: (v: string | null) => void;
  tokenValue: string; setToken: (t: string) => void;
  theme: "dark" | "light"; themeMode: "dark" | "light" | "system"; setThemeMode: (v: "dark" | "light" | "system") => void; toggleTheme: () => void;
  workspaces: WorkspaceSummary[]; configuration: WorkspaceConfiguration | null; workspaceError: string;
  workspaceChange: string;
  authReady: boolean; me: Me | null; readOnly: boolean; isOperator: boolean;
  toast: (text: string, kind?: ToastT["kind"]) => void;
  toasts: ToastT[];
}


const noop = () => undefined;
const fallback: AppState = {
  workspaces: [], configuration: null, workspaceError: "", workspaceChange: "",
  audience: "general", setAudience: noop, asOf: null, setAsOf: noop, tokenValue: "demo", setToken: noop,
  theme: "dark", themeMode: "dark", setThemeMode: noop, toggleTheme: noop, authReady: false, me: null, readOnly: false, isOperator: true, toast: noop, toasts: [],
};
const Ctx = createContext<AppState>(fallback);
export const useApp = () => useContext(Ctx);

const ROLES = ["viewer", "analyst", "operator", "admin"];

export function AppProvider({ children, initial }: { children: ReactNode; initial?: Partial<AppState> }) {
  const workspaceId = routeWorkspace();
  const preference = (key: string) => workspaceId ? `${key}:${workspaceId}` : key;
  const [configuration, setConfiguration] = useState<WorkspaceConfiguration | null>(null);
  const [workspaces, setWorkspaces] = useState<WorkspaceSummary[]>([]);
  const [workspaceError, setWorkspaceError] = useState("");
  const [workspaceChange, setWorkspaceChange] = useState("");
  const [params, setParams] = useSearchParams();
  const shared = sharedView(params.toString());
  const [savedAudience, setAud] = useState<Audience>(() => load(preference("audience"), ""));
  const [savedAsOf, setAs] = useState<string | null>(() => {
    const v = load(preference("as_of"), "", "session") || null;
    setApiAsOf(v);
    return v;
  });
  const candidateAudience = shared.audience ?? savedAudience;
  const allowedAudiences = configuration?.settings.audiences.filter((a) => configuration.me.audiences.includes(a.id));
  const audience = !allowedAudiences || allowedAudiences.some((a) => a.id === candidateAudience) ? candidateAudience || "general"
    : allowedAudiences.find((a) => a.id === configuration?.settings.default_audience)?.id ?? allowedAudiences[0]?.id ?? "";
  const asOf = shared.asOf !== undefined ? shared.asOf : savedAsOf;
  setApiAsOf(asOf);
  useEffect(() => {
    if (shared.asOf !== undefined) { save(preference("as_of"), shared.asOf, "session"); setAs(shared.asOf); }
    if (shared.audience !== undefined) { save(preference("audience"), shared.audience); setAud(shared.audience); }
  }, [shared.asOf, shared.audience]);
  const [tokenValue, setTok] = useState(() => load("token", "demo"));
  const [themeMode, setMode] = useState<"dark" | "light" | "system">(() => { const v = load("theme", "dark"); return v === "light" || v === "system" ? v : "dark"; });
  const [systemDark, setSystemDark] = useState(() => window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? true);
  const theme = themeMode === "system" ? (systemDark ? "dark" : "light") : themeMode;
  const setThemeMode = useCallback((v: "dark" | "light" | "system") => { save("theme", v); setMode(v); }, []);
  useEffect(() => { const m = window.matchMedia?.("(prefers-color-scheme: dark)"); if (!m) return; const h = () => setSystemDark(m.matches); m.addEventListener("change", h); return () => m.removeEventListener("change", h); }, []);
  const [authReady, setAuthReady] = useState(false);
  const [me, setMe] = useState<Me | null>(null);
  const [toasts, setToasts] = useState<ToastT[]>([]);

  useEffect(() => {
    const syncAccount = (event: StorageEvent) => {
      if (event.storageArea !== localStorage || (event.key !== null && !["fundthesia_token", "fi_token"].includes(event.key))) return;
      const next = load("token", "demo");
      if (next === tokenValue) return;
      // App's auth gate unmounts private views, requests and streams before the
      // new identity is loaded. API calls already read the shared preference.
      setAuthReady(false);
      setMe(null);
      setConfiguration(null);
      setWorkspaces([]);
      setToasts([]);
      setTok(next);
    };
    window.addEventListener("storage", syncAccount);
    return () => window.removeEventListener("storage", syncAccount);
  }, [tokenValue]);

  useEffect(() => { document.documentElement.setAttribute("data-theme", theme); }, [theme]);
  useEffect(() => { document.documentElement.setAttribute("data-presentation", audienceInfo(configuration, audience).presentation); }, [audience, configuration]);
  useEffect(() => {
    let live = true;
    let navigating = false;
    setAuthReady(false);
    setWorkspaceError("");
    setWorkspaceChange("");
    setConfiguration(null);
    (async () => {
      try {
        const identity = await api.get<Me>("/auth/me");
        if (!live) return;
        setMe(identity);
        const choices = await api.get<WorkspaceSummary[]>("/workspaces");
        if (!live) return;
        setWorkspaces(choices);
        if (workspaceId) {
          const config = await api.get<WorkspaceConfiguration>(`/workspaces/${workspaceId}/configuration`);
          if (live) { setConfiguration(config); setMe(config.me); }
        } else if (!["/workspaces", "/login", "/auth/callback"].includes(appRoute())) {
          const chosen = choices.find((w) => w.id === identity.workspace_id && w.status === "active")
            ?? choices.find((w) => w.status === "active");
          navigating = true;
          window.location.replace(chosen ? workspaceHref(chosen.id, appRoute() + window.location.search + window.location.hash) : appPath("/workspaces"));
        }
      } catch (error) {
        if (!live) return;
        if (error instanceof ApiError && error.status === 401) setMe(null);
        else setWorkspaceError(friendly(error));
      } finally { if (live && !navigating) setAuthReady(true); }
    })();
    return () => { live = false; };
  }, [tokenValue]);

  useEffect(() => {
    if (!configuration || !me || workspaceChange) return;
    let live = true, pending = false;
    async function refreshSharedConfiguration() {
      if (pending) return;
      pending = true;
      try {
        const fresh = await api.get<WorkspaceConfiguration>(`/workspaces/${configuration!.workspace.id}/configuration`);
        if (!live) return;
        if (fresh.revision !== configuration!.revision || fresh.catalog_hash !== configuration!.catalog_hash) {
          setWorkspaceChange("Shared workspace configuration changed. Reload to use the current settings; your unsaved edits are still shown.");
        } else if (JSON.stringify([fresh.me, fresh.workspace]) !== JSON.stringify([configuration!.me, configuration!.workspace])) {
          setConfiguration(fresh); setMe(fresh.me);
        }
      } catch (e) {
        if (live && e instanceof ApiError && [401, 403, 404].includes(e.status)) {
          setConfiguration(null); setWorkspaceError("Workspace access changed. Choose an available workspace or sign in again.");
        }
      } finally { pending = false; }
    }
    const timer = setInterval(refreshSharedConfiguration, 30_000);
    window.addEventListener("focus", refreshSharedConfiguration);
    window.addEventListener("fundthesia:configuration-updated", refreshSharedConfiguration);
    return () => { live = false; clearInterval(timer); window.removeEventListener("focus", refreshSharedConfiguration); window.removeEventListener("fundthesia:configuration-updated", refreshSharedConfiguration); };
  }, [configuration, tokenValue, workspaceChange]);

  const setAudience = useCallback((a: Audience) => { save(preference("audience"), a); setAud(a); setParams((p) => { const next = new URLSearchParams(p); next.set("lens", a); return next; }, { replace: true }); }, [setParams]);
  const setAsOf = useCallback((v: string | null) => { setApiAsOf(v); save(preference("as_of"), v, "session"); setAs(v); setParams((p) => { const next = new URLSearchParams(p); next.set("as_of", v ?? "live"); return next; }, { replace: true }); }, [setParams]);
  const setToken = useCallback((t: string) => { const next = t === "session" ? `session:${Date.now()}` : t || "demo"; save("token", next); setAuthReady(false); setMe(null); setTok(next); }, []);
  const toggleTheme = useCallback(() => setThemeMode(theme === "dark" ? "light" : "dark"), [theme, setThemeMode]);
  const toast = useCallback((text: string, kind: ToastT["kind"] = "info") => {
    const id = Date.now() + Math.random();
    setToasts((ts) => [...ts, { id, text, kind }]);
    setTimeout(() => setToasts((ts) => ts.filter((t) => t.id !== id)), 4500);
  }, []);

  const value = useMemo<AppState>(() => ({
    workspaces, configuration, workspaceError, workspaceChange, audience, setAudience, asOf, setAsOf, tokenValue, setToken, theme, themeMode, setThemeMode, toggleTheme, authReady, me, toast, toasts,
    readOnly: Boolean(me?.read_only || workspaceChange),
    isOperator: me ? ROLES.indexOf(me.role ?? "viewer") >= 2 : false,
    ...initial,
  }), [workspaces, configuration, workspaceError, workspaceChange, audience, setAudience, asOf, setAsOf, tokenValue, setToken, theme, themeMode, setThemeMode, toggleTheme, authReady, me, toast, toasts, initial]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
