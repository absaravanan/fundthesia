import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { WorkflowExplorer, type FlowDefinition } from "../components/intel/WorkflowExplorer";
vi.mock("../context", () => ({ useApp: () => ({ tokenValue: "admin" }) }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const flow: FlowDefinition = { source: "run_snapshot", name: "test", steps: [
  { id: "prefilter", block: "news.prefilter", depends_on: [], input_from: [], fan_out: false },
  { id: "extract", block: "news.extract", depends_on: ["prefilter"], input_from: ["prefilter"], fan_out: true },
] };
it("opens stage boundaries and filtered reasons from the interactive graph", async () => {
  const fetcher = vi.fn(async (url: string) => new Response(JSON.stringify({ coverage: "snapshot", total: 1, retained: 1,
    truncated: false, redacted: false, notes: [], decision_counts: { dropped: 1 }, attempts: [],
    records: url.includes("view=filtered") ? [{ unit_id: "story-2", title: "Unrelated webinar", status: "dropped", drop_reason: "Below relevance threshold" }] : [{ value: "stage value" }],
  })));
  vi.stubGlobal("fetch", fetcher);
  render(<MemoryRouter><WorkflowExplorer runId="test" steps={[]} flow={flow} /></MemoryRouter>);
  await screen.findByText("stage value");
  fireEvent.click(screen.getByRole("button", { name: /Stage 2:/ }));
  await screen.findByText("stage value");
  fireEvent.click(screen.getByRole("tab", { name: "Filtered / no result" }));
  await screen.findByText("Below relevance threshold");
  expect(fetcher.mock.calls.some(([url]) => url.includes("/stages/extract?view=filtered"))).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
  expect(screen.getByRole("button", { name: "110%" })).toBeTruthy();
});
it("labels missing historical boundaries without manufacturing records", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ coverage: "unavailable", total: 0, retained: 0,
    records: [], notes: ["Exact boundary was not retained."], decision_counts: {}, attempts: [] }))));
  render(<MemoryRouter initialEntries={["/?stage=extract"]}><WorkflowExplorer runId="old" steps={[]} flow={flow} /></MemoryRouter>);
  await screen.findByText("Historical trace unavailable");
  expect(screen.getByText("Exact boundary was not retained.")).toBeTruthy();
  expect(screen.getByRole("button", { name: /Stage 2:/ }).getAttribute("aria-pressed")).toBe("true");
});
