import { appPath } from "./appPath";
import { lazy, Suspense } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router";
import { EvidenceDrawer } from "./components/intel/EvidenceDrawer";
import { PageBoundary } from "./components/PageBoundary";
import { Loading } from "./components/ui";
import { CompletionToast } from "./components/chat/CompletionToast";
import { useApp } from "./context";
import { researchDestination, researchLanding } from "./navigation";
import { ConsoleSections } from "./layout/ConsoleSections";
import { Shell } from "./layout/Shell";
import { Toasts } from "./layout/WorkspaceControls";

const PersonalPreferences = lazy(() => import("./pages/PersonalPreferences"));
const Workspaces = lazy(() => import("./pages/Workspaces"));
const WorkspaceSettings = lazy(() => import("./pages/WorkspaceSettings"));
const Entities = lazy(() => import("./pages/intel/Entities"));
const EntityDetail = lazy(() => import("./pages/intel/Entities").then((m) => ({ default: m.EntityDetail })));
const Login = lazy(() => import("./pages/Login"));
const Usage = lazy(() => import("./pages/admin/Usage"));
const Users = lazy(() => import("./pages/admin/Users"));
const Collection = lazy(() => import("./pages/admin/Collection"));
const Library = lazy(() => import("./pages/admin/Library"));
const Memory = lazy(() => import("./pages/admin/Memory"));
const FetchedData = lazy(() => import("./pages/admin/FetchedData"));
const Inbox = lazy(() => import("./pages/intel/Inbox"));
const Drafts = lazy(() => import("./pages/intel/Drafts"));
const Today = lazy(() => import("./pages/intel/Today"));
const Insight = lazy(() => import("./pages/intel/Insight"));
const Book = lazy(() => import("./pages/intel/Book"));
const Position = lazy(() => import("./pages/intel/Position"));
const Radar = lazy(() => import("./pages/intel/Radar"));
const Theses = lazy(() => import("./pages/intel/Theses"));
const Thesis = lazy(() => import("./pages/intel/Thesis"));
const Reports = lazy(() => import("./pages/intel/Reports"));
const Report = lazy(() => import("./pages/intel/Report"));
const Corrections = lazy(() => import("./pages/intel/Corrections"));
const Ask = lazy(() => import("./components/chat/ChatScreen"));
const Watch = lazy(() => import("./pages/intel/Watch"));
const Register = lazy(() => import("./pages/system/Register"));
const Filtered = lazy(() => import("./pages/system/Filtered"));
const Quality = lazy(() => import("./pages/system/Quality"));
const Runs = lazy(() => import("./pages/system/Runs"));
const Run = lazy(() => import("./pages/system/Run"));
const Schedules = lazy(() => import("./pages/system/Schedules"));
const Ops = lazy(() => import("./pages/system/Ops"));
const Tasks = lazy(() => import("./pages/system/Tasks"));

function LegacySystem() {
  const { pathname, search, hash } = useLocation();
  return <Navigate to={pathname.replace(/^\/intel\/system/, "/admin") + search + hash} replace />;
}

function ContextRedirect({ to }: { to: string }) {
  const { search, hash } = useLocation();
  return <Navigate to={to + search + hash} replace />;
}

function LibraryRoute({ section }: { section: string }) { return <ContextRedirect to={`/admin/library/${section}`} />; }

function LegacyDirectory() {
  const { pathname, search, hash } = useLocation();
  return <Navigate to={researchDestination(pathname) + search + hash} replace />;
}

function SystemRedirect() {
  const { pathname, search, hash } = useLocation();
  return <Navigate to={pathname.replace(/^\/system/, "/admin").replace(/^\/admin\/quality/, "/admin/evals") + search + hash} replace />;
}

function SharedConfigurationNotice() {
  const { workspaceChange, configuration } = useApp();
  return <>{configuration?.workspace.status === "archived" && <div className="panel row between" role="status"><p>Archived workspace · Saved records are available. Restore the workspace to start new work.</p><a href={appPath("/workspaces")}>Manage workspaces</a></div>}{workspaceChange && <div className="panel row between" role="status"><p>{workspaceChange}</p><button onClick={() => window.location.reload()}>Reload shared configuration</button></div>}</>;
}

export default function App() {
  const location = useLocation();
  const { authReady, me, configuration, workspaceError } = useApp();
  if (location.pathname === "/login" || location.pathname === "/auth/callback") return <Suspense fallback={<Loading />}><Login /></Suspense>;
  if (!authReady) return <Loading label="Signing in…" />;
  if (workspaceError) return <main className="main"><h1>Workspace unavailable</h1><p role="alert">{workspaceError}</p><a href={appPath("/workspaces")}>Choose workspace</a> <button onClick={() => window.location.reload()}>Retry</button></main>;
  if (!me) return <Navigate to="/login" state={{ from: location.pathname + location.search + location.hash }} replace />;
  if (location.pathname === "/workspaces") return <Suspense fallback={<Loading />}><Workspaces /></Suspense>;
  if (configuration && !configuration.workspace.runtime_ready && location.pathname !== "/admin/users") return <main className="main max-w-4xl mx-auto"><SharedConfigurationNotice /><Suspense fallback={<Loading />}><WorkspaceSettings /></Suspense><Toasts /></main>;
  const landing = researchLanding(configuration);
  const destination = researchDestination(location.pathname);
  const capability = [["/intel/book", "portfolio"], ["/intel/radar", "benchmarking"], ["/intel/theses", "theses"], ["/intel/entities", "entities"], ["/intel/reports", "reports"], ["/intel/watch", "watch"], ["/intel/ask", "chat"]].find(([prefix]) => destination === prefix || destination.startsWith(prefix + "/"))?.[1];
  const disabledView = configuration && capability && !configuration.navigation.some((v) => v.capability === capability);
  return (
    <div className="app">
      <a href="#main" className="sr-only">Skip to content</a>
      <Shell>
        <main className={location.pathname.startsWith("/intel/ask") ? "h-full" : "main"} id="main">
          <SharedConfigurationNotice />
          <ConsoleSections />
          <PageBoundary key={location.pathname}>{disabledView ? <div className="panel"><h1>View disabled</h1><p>This view is disabled in the shared workspace settings.</p></div> : <Suspense fallback={<Loading />}>
            <Routes>
              <Route path="/" element={<ContextRedirect to={landing} />} />
              <Route path="/workspace/settings" element={<WorkspaceSettings />} />
              <Route path="/intel/preferences" element={<PersonalPreferences />} />
              <Route path="/intel/entities" element={<Entities />} />
              <Route path="/intel/entities/:entityId" element={<EntityDetail />} />
              <Route path="/intel/labs/*" element={<LegacyDirectory />} />
              <Route path="/intel/people/*" element={<LegacyDirectory />} />
              <Route path="/intel" element={<Today />} />
              <Route path="/intel/today" element={<ContextRedirect to="/intel" />} />
              <Route path="/intel/insight/:id" element={<Insight />} />
              <Route path="/intel/insights/:id" element={<Insight />} />
              <Route path="/intel/book" element={<Book />} />
              <Route path="/intel/book/:ticker" element={<Position />} />
              <Route path="/intel/radar" element={<Radar />} />
              <Route path="/intel/theses" element={<Theses />} />
              <Route path="/intel/theses/:id" element={<Thesis />} />
              <Route path="/intel/reports" element={<Reports />} />
              <Route path="/intel/reports/corrections" element={<Corrections />} />
              <Route path="/intel/reports/:id" element={<Report />} />
              <Route path="/intel/ask" element={<Ask />} />
              <Route path="/intel/ask/:chatId" element={<Ask />} />
              <Route path="/intel/inbox" element={<Inbox />} />
              <Route path="/intel/watch" element={<Watch />} />
              <Route path="/intel/drafts" element={<Drafts />} />
              <Route path="/intel/tasks" element={<Tasks />} />
              <Route path="/intel/tasks/:id" element={<Tasks />} />
              <Route path="/intel/runs" element={<Runs />} />
              <Route path="/intel/runs/:id" element={<Run />} />
              <Route path="/intel/filtered" element={<Filtered />} />
              <Route path="/intel/system/*" element={<LegacySystem />} />
              <Route path="/admin/usage" element={<Usage />} />
              <Route path="/admin/memory" element={<Memory />} />
              <Route path="/admin/fetched" element={<FetchedData />} />
              <Route path="/admin/library/:section" element={<Library />} />
              {["documents", "wiki", "files", "quick-prompts"].map((section) => <Route key={section} path={`/admin/${section}`} element={<LibraryRoute section={section} />} />)}
              <Route path="/admin/users" element={<Users />} />
              <Route path="/admin/:page" element={<Collection />} />
              <Route path="/admin/quality" element={<ContextRedirect to="/admin/evals" />} />
              <Route path="/admin" element={<ContextRedirect to="/admin/ops" />} />
              <Route path="/admin/register" element={<Register />} />
              <Route path="/admin/filtered" element={<Filtered />} />
              <Route path="/admin/evals" element={<Quality />} />
              <Route path="/admin/experiments" element={<Quality defaultTab="trials" />} />
              <Route path="/admin/runs" element={<Runs />} />
              <Route path="/admin/runs/:id" element={<Run />} />
              <Route path="/admin/schedules" element={<Schedules />} />
              <Route path="/admin/ops" element={<Ops />} />
              <Route path="/admin/tasks" element={<Tasks />} />
              <Route path="/admin/tasks/:id" element={<Tasks />} />
              <Route path="/system/*" element={<SystemRedirect />} />
              <Route path="*" element={<div className="empty">Page not found.</div>} />
            </Routes>
          </Suspense>}</PageBoundary>
        </main>
      </Shell>
      <EvidenceDrawer />
      <Toasts />
      <CompletionToast />
    </div>
  );
}
