import { chooseSelect, openSelect } from "./select-helpers";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { apiUrl, routeWorkspace, workspaceBase, workspaceHref, type WorkspaceConfiguration, type WorkspaceSummary } from "../workspace";
import WorkspaceSettings from "../pages/WorkspaceSettings";
import Workspaces from "../pages/Workspaces";
import { ApiError, friendly } from "../api";

const config: WorkspaceConfiguration = {
  workspace: { id: "credit_fund", slug: "credit-fund", name: "Credit research", status: "active", runtime_ready: true },
  revision: 3,
  settings: { schema_version: 1, audiences: [{ id: "credit", name: "Credit committee", description: "Credit risks" }], default_audience: "credit",
    entity_types: [{ id: "issuer", name: "Issuer", plural: "Issuers", fields: {} }],
    views: [{ capability: "feed", label: "Credit monitor", enabled: true }], landing_capability: "feed",
    publication: { verification: "required", review_required: true, scheduled_publication: false }, operations: { monthly_budget_usd: 10, retention_days: null } },
  navigation: [{ capability: "feed", label: "Credit monitor", path: "/intel" }],
  me: { workspace_id: "credit_fund", user_id: "alice", role: "admin", audiences: ["credit"], read_only: false, permissions: [] },
  permissions: { manage_settings: true, publish_insights: true },
};
const toast = vi.fn();
let activeConfig = config;
let directory: WorkspaceSummary[] = [];
vi.mock("../context", () => ({ useApp: () => ({ configuration: activeConfig, toast, workspaces: directory, me: { read_only: false } }) }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); activeConfig = config; directory = []; });

it("qualifies every data path with the URL workspace while keeping identity and directory paths global", () => {
  const url = "/w/credit_fund/intel/ask/private";
  for (const path of ["/intel/feed?audience=credit", "/conversations/private/turns/1/events", "/admin/knowledge/upload", "/system/runs/run-1"]) {
    expect(apiUrl(path, url)).toBe(`/api/workspaces/credit_fund${path}`);
  }
  expect(apiUrl("/auth/me", url)).toBe("/api/auth/me");
  expect(apiUrl("/workspaces/credit_fund/configuration", url)).toBe("/api/workspaces/credit_fund/configuration");
  expect(routeWorkspace(url)).toBe("credit_fund");
  expect(workspaceBase(url)).toBe("/w/credit_fund");
  expect(workspaceHref("other_fund", "/intel")).toBe("/w/other_fund/intel");
  expect(() => routeWorkspace("/w/invalid%2Fworkspace/intel")).toThrow();
  expect(() => apiUrl("//other.test/data", url)).toThrow();
});

it("saves a shared settings draft and exposes a concrete preview before activation", async () => {
  const calls: { url: string; method: string; body: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    const body = options.body ? JSON.parse(String(options.body)) : null;
    calls.push({ url, method: options.method ?? "GET", body });
    const response = url.endsWith("/configuration") ? config
      : url.endsWith("/configuration/drafts") ? { version: 4, based_on: 3, settings: body.settings, change_note: body.change_note, activated: false, created_by: "alice" }
      : [];
    return new Response(JSON.stringify(response));
  }));
  render(<MemoryRouter><WorkspaceSettings /></MemoryRouter>);
  await waitFor(() => expect(calls.some((c) => c.url.endsWith("/configuration/revisions"))).toBe(true));
  fireEvent.change(screen.getByLabelText("Audience 1 name"), { target: { value: "Investment committee" } });
  fireEvent.change(screen.getByLabelText("Change note"), { target: { value: "Rename the audience for every member" } });
  fireEvent.click(screen.getByRole("button", { name: "Save configuration draft" }));
  await screen.findByRole("heading", { name: "Review revision 4" });
  expect(screen.getByRole("button", { name: "Publish shared settings" })).toBeTruthy();
  const saved = calls.find((c) => c.url.endsWith("/configuration/drafts"));
  expect(saved?.body.based_on).toBe(3);
  expect(saved?.body.settings.audiences[0].name).toBe("Investment committee");
  expect(calls.some((c) => c.url.endsWith("/activate"))).toBe(false);
});

it("offers stale-setting recovery without discarding the editor's unsaved text", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/configuration/drafts")
    ? new Response(JSON.stringify({ detail: "workspace settings changed; reload before saving" }), { status: 409 })
    : new Response(JSON.stringify(url.endsWith("/configuration") ? config : []))));
  render(<MemoryRouter><WorkspaceSettings /></MemoryRouter>);
  fireEvent.change(screen.getByLabelText("Audience 1 name"), { target: { value: "Unsaved committee" } });
  fireEvent.click(screen.getByRole("button", { name: "Save configuration draft" }));
  await screen.findByText(/Your edits are still shown below/);
  expect(screen.getByRole("button", { name: "Reload shared settings" })).toBeTruthy();
  const editor = screen.getByLabelText("Audience 1 name") as HTMLInputElement;
  expect(editor.value).toBe("Unsaved committee");
  expect(editor.matches(":disabled")).toBe(true);
});

it("keeps audience and landing references valid through ordinary settings controls", async () => {
  activeConfig = { ...config, settings: { ...config.settings,
    audiences: [...config.settings.audiences, { id: "audience_2", name: "Other committee", description: "" }],
    views: [...config.settings.views, { capability: "reports", label: "Research reports", enabled: true }] } };
  let submitted: any;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (url.endsWith("/configuration/drafts")) {
      submitted = JSON.parse(String(options?.body));
      return new Response(JSON.stringify({ version: 4, settings: submitted.settings }));
    }
    return new Response(JSON.stringify(url.endsWith("/configuration") ? activeConfig : []));
  }));
  render(<MemoryRouter><WorkspaceSettings /></MemoryRouter>);
  fireEvent.change(screen.getByLabelText("Audience 1 identifier"), { target: { value: "credit_research" } });
  expect(screen.getByLabelText("Default audience").getAttribute("data-value")).toBe("credit_research");
  fireEvent.click(screen.getAllByRole("button", { name: "Remove" })[0]);
  expect(screen.getByLabelText("Default audience").getAttribute("data-value")).toBe("audience_2");
  expect((screen.getByRole("button", { name: "Remove" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Add audience" }));
  fireEvent.click(screen.getByRole("button", { name: "Add audience" }));
  expect((screen.getByLabelText("Audience 3 identifier") as HTMLInputElement).value).toBe("audience_3");
  fireEvent.click(screen.getByRole("checkbox", { name: "Overview" }));
  expect(screen.getByLabelText("Landing view").getAttribute("data-value")).toBe("reports");
  expect((screen.getByRole("checkbox", { name: "Reports" }) as HTMLInputElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Save configuration draft" }));
  await screen.findByRole("heading", { name: "Review revision 4" });
  expect(submitted.settings.default_audience).toBe("audience_2");
  expect(new Set(submitted.settings.audiences.map((a: { id: string }) => a.id)).size).toBe(3);
  expect(submitted.settings.landing_capability).toBe("reports");
});

it("explains server validation failures without exposing rejected input values", () => {
  const message = friendly(new ApiError(422, { detail: [{ loc: ["body", "audiences", 0, "id"], msg: "String should match the identifier pattern", input: "private rejected value" }] }, "422 Unprocessable Entity"));
  expect(message).toBe("audiences.0.id: String should match the identifier pattern");
  expect(message).not.toContain("private rejected value");
});

it.each([true, false])("offers restore only to an administrator with write access (read-only=%s)", (readOnly) => {
  directory = [{ ...config.workspace, status: "archived", role: "admin", read_only: readOnly }];
  render(<MemoryRouter><Workspaces /></MemoryRouter>);
  expect(Boolean(screen.queryByRole("button", { name: "Restore workspace" }))).toBe(!readOnly);
  if (readOnly) expect(screen.getByText(/Ask an administrator with write access/)).toBeTruthy();
});

it("keeps research activation separate from creation and unpublished settings", () => {
  activeConfig = { ...config, workspace: { ...config.workspace, runtime_ready: false } };
  vi.stubGlobal("fetch", vi.fn(async () => new Response("[]")));
  render(<MemoryRouter><WorkspaceSettings /></MemoryRouter>);
  expect(screen.getByRole("heading", { name: "Finish workspace setup" })).toBeTruthy();
  const start = screen.getByRole("button", { name: "Start workspace research" }) as HTMLButtonElement;
  expect(start.disabled).toBe(false);
  fireEvent.change(screen.getByLabelText("Audience 1 name"), { target: { value: "Unpublished committee" } });
  expect(start.disabled).toBe(true);
});

it("saves audience content filters, radar lanes and digest variations through settings controls", async () => {
  let submitted: any;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (url.endsWith("/configuration/drafts")) {
      submitted = JSON.parse(String(options?.body));
      return new Response(JSON.stringify({ version: 4, settings: submitted.settings }));
    }
    return new Response(JSON.stringify(url.endsWith("/configuration") ? config : []));
  }));
  render(<MemoryRouter><WorkspaceSettings /></MemoryRouter>);
  fireEvent.blur(screen.getByLabelText("Audience 1 insight types"), { target: { value: "regulation, financing" } });
  fireEvent.blur(screen.getByLabelText("Audience 1 radar lanes"), { target: { value: "regulatory: regulation\ncapital: financing" } });
  chooseSelect(screen.getByLabelText("Audience 1 minimum tier"), "high");
  fireEvent.blur(screen.getByLabelText("Audience 1 digest headings en"), { target: { value: "Credit changes\nCommittee actions" } });
  fireEvent.click(screen.getByRole("button", { name: "Save configuration draft" }));
  await screen.findByRole("heading", { name: "Review revision 4" });
  expect(submitted.settings.audiences[0]).toMatchObject({
    id: "credit", insight_types: ["regulation", "financing"], minimum_tier: "high",
    lanes: { regulatory: ["regulation"], capital: ["financing"] },
    digest_sections: { en: ["Credit changes", "Committee actions"] },
  });
});

it("configures research panels per type without adding a specialized navigation section", async () => {
  let submitted: any;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (url.endsWith("/configuration/drafts")) {
      submitted = JSON.parse(String(options?.body));
      return new Response(JSON.stringify({ version: 4, settings: submitted.settings }));
    }
    return new Response(JSON.stringify(url.endsWith("/configuration") ? config : []));
  }));
  render(<MemoryRouter><WorkspaceSettings /></MemoryRouter>);
  const type = config.settings.entity_types[0];
  fireEvent.blur(screen.getByLabelText(`Metrics for ${type.name}`), { target: { value: "headcount, revenue" } });
  fireEvent.click(screen.getByLabelText(`${type.name} metrics panel`));
  fireEvent.click(screen.getByRole("button", { name: "Save configuration draft" }));
  await screen.findByRole("heading", { name: "Review revision 4" });
  expect(submitted.settings.entity_types[0].research).toEqual({ metrics: ["headcount", "revenue"], sections: ["metrics"] });
  expect(submitted.settings.views.some((view: any) => view.capability === "labs")).toBe(false);
});
