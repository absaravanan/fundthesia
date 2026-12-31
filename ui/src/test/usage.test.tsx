import { chooseSelect, openSelect } from "./select-helpers";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Usage from "../pages/admin/Usage";

let allowed = true, readonly = false, replay: string | null = null;
vi.mock("../context", () => ({ useApp: () => ({ tokenValue: "admin", me: { workspace_id: "test", permissions: allowed ? ["console:view_usage", "console:manage_usage"] : [] }, readOnly: readonly, asOf: replay, toast: vi.fn() }) }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); allowed = true; readonly = false; replay = null; });
const metrics = { calls: 4, cost_usd: 2, tokens: 120, input_tokens: 100, output_tokens: 20, cached_tokens: 10, reasoning_tokens: 5, cache_hits: 1, successes: 3, success_rate: .75, cost_per_success: 2/3, avg_latency_ms: 300, failure_cost_usd: .2, provider_cost_usd: 1, estimated_cost_usd: 1, legacy_calls: 0, unknown_mode_calls: 0, missing_usage_calls: 0 };
const ledger = { recorded_cost_usd: 2, settled_usd: 2, legacy_usd: 0, reserved_usd: 1, uncertain_usd: .5, committed_usd: 3.5 };
const data = { start: "2026-11-10", end: "2026-11-16", mode: "all", totals: metrics, previous: { ...metrics, cost_usd: 1 }, visible_totals: metrics, private_calls: 2, daily: [{ day: "2026-11-16", cost_usd: 2, tokens: 120, calls: 4 }], ledger, research: { completed_runs: 1, cost_usd: 2, cost_per_completed_run: 2 }, month: { ...ledger, forecast_usd: 5, assumption: "Constant daily rate" }, groups: { model: [{ ...metrics, key: "test/model" }] }, insights: [{ title: "Largest cost driver", detail: "Expensive work", action: "Review runs", dimension: "model", key: "test/model" }] };
const settings = { alerts_enabled: true, alert_percent: 80, budgets: [{ id: "budget", scope: "global", scope_key: "*", period: "month", cap_usd: 10, spent_usd: 3, action: "skip_llm", degrade_to: null, hard: true, from_workspace_settings: false }] };
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
function view(path = "/admin/usage") { render(<MemoryRouter initialEntries={[path]}><Usage /></MemoryRouter>); }
function mock() {
  const fetch = vi.fn(async (url: string, _options?: RequestInit) => url.includes("/settings") || url.includes("/budgets") ? json(settings) : url.includes("/calls") ? json({ total: 28, items: [] }) : json(data));
  vi.stubGlobal("fetch", fetch); return fetch;
}
it("blocks nonadmins without requesting usage data", () => {
  allowed = false; const fetch = mock(); view(); expect(screen.getByText("Workspace admin access required.")).toBeTruthy(); expect(fetch).not.toHaveBeenCalled();
});
it("shows accounting and insight evidence and drills into a category", async () => {
  const fetch = mock(); view();
  await screen.findByText("Largest cost driver");
  expect(screen.getByText(/2 other private calls/)).toBeTruthy();
  expect(screen.getByText("Uncertain charges")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "test/model" }));
  await waitFor(() => expect(fetch.mock.calls.some(([url]) => url.includes("dimension=model") && url.includes("key=test%2Fmodel"))).toBe(true));
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  await waitFor(() => expect(fetch.mock.calls.some(([url]) => url.includes("offset=25"))).toBe(true));
});
it("requires valid custom dates before loading and preserves activity filtering", async () => {
  const fetch = mock(); view("/admin/usage?range=custom");
  expect(screen.getByText("Choose a valid start and end date.")).toBeTruthy(); expect(fetch).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-11-10" } });
  fireEvent.change(screen.getByLabelText("Through"), { target: { value: "2026-11-15" } });
  await screen.findByText("Largest cost driver");
  chooseSelect(screen.getByLabelText("Activity"), "live");
  await waitFor(() => expect(fetch.mock.calls.some(([url]) => url.includes("mode=live") && url.includes("start=2026-11-10"))).toBe(true));
});
it("saves alert preferences and prevents changing hard budget enforcement", async () => {
  const fetch = mock(); view(); fireEvent.click(screen.getByRole("tab", { name: "Settings" }));
  await screen.findByRole("button", { name: "Save alerts" });
  fireEvent.change(screen.getByLabelText("Alert at % of budget"), { target: { value: "70" } });
  fireEvent.click(screen.getByRole("button", { name: "Save alerts" }));
  await act(async () => {});
  const request = fetch.mock.calls.find(([url, options]) => url.includes("/settings") && options?.method === "PUT") as unknown as [string, RequestInit] | undefined;
  expect(request?.[1].method).toBe("PUT"); expect(JSON.parse(String(request?.[1].body)).alert_percent).toBe(70);
  fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  expect((screen.getByLabelText("At limit") as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByLabelText("Limit (USD)") as HTMLInputElement).max).toBe("10");
});
it("disables settings writes during replay", async () => {
  replay = "2026-11-10"; mock(); view(); fireEvent.click(screen.getByRole("tab", { name: "Settings" }));
  expect((await screen.findByRole("button", { name: "Save budget" }) as HTMLButtonElement).disabled).toBe(true);
});
