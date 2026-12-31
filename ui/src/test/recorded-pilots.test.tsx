import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Quality from "../pages/system/Quality";
import { PilotRateDisplay, RecordedPilots } from "../components/investments/RecordedPilots";

vi.mock("../components/investments/ResearchEvaluation", () => ({ ResearchEvaluation: () => <p>Human review area</p> }));

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const uncertain = { successes: 3, failures: 12, unclear: 5, total: 20, rate: null, resolved_rate: 0.2, resolved_denominator: 15, full_cohort_bounds: [0.15, 0.4] as [number, number] };
const rate = { successes: 9, failures: 1, unclear: 0, total: 10, rate: 0.9 };
const summary = { id: "pilot-a", title: "Frozen research pilot", evaluator_type: "ai", status: "scored", recorded_at: "2026-11-29T10:00:00Z", unique_review_items: 1, cohort_counts: {}, fingerprint: "hash" };
const detail = { ...summary, results: { metrics: { extraction: { fully_supported: rate, novelty: uncertain }, ranking: { investment: { precision_at_10: rate, random_eligible_usefulness: rate, action_sensible_top10: rate, action_sensible_random: rate, lift: { difference_percentage_points: 0, ratio: 1 } } }, missed_useful: { terminal_intake20: { useful_to_either_audience: uncertain } } }, limitations: ["Not overall recall"] }, provenance: { method: "One AI judgment per item", model: "AI snapshot unavailable" }, holdout: { n: 1, counts: { before: { fully_supported: 0, qualifiers_preserved: 0, useful_core_preserved: 1, abstentions: 0, count: 1 }, after: { fully_supported: 1, qualifiers_preserved: 1, useful_core_preserved: 1, abstentions: 0, count: 1 } }, paired_preferences: { before: 0, after: 1, tie: 0 }, limitations: ["Position bias is confounded with prompt version."] }, protocol: "Frozen rubric", report: "Report", limitations: [], integrity: { verified: true, artifact_hashes: { source: "hash" } } };

it("keeps unclear observations in the denominator and never presents resolved-only rate as the result", () => {
  render(<PilotRateDisplay value={uncertain} />);
  expect(screen.getByText("3/20")).toBeTruthy();
  expect(screen.getByText("Rate unresolved")).toBeTruthy();
  expect(screen.getByText("5 unclear")).toBeTruthy();
  expect(screen.getByText("Possible range: 15%–40%")).toBeTruthy();
  expect(screen.queryByText("20%")).toBeNull();
});

it("loads sample evidence only on request, labels AI judgment and safely renders retained text", async () => {
  const fetch = vi.fn(async (input: string) => {
    const url = String(input);
    const body = url.endsWith("/items") ? [{ review_id: "R0001", kind: "finding", claim: "A bounded claim", finding_id: "ins_saved", memberships: ["accepted_random30"], label: { supported: "partly", notes: "Benchmark scope omitted", evaluator_type: "ai" }, source_passages: [], sources: [{ source_id: "src", title: "Paper source", url: "javascript:alert(1)", full_text: "<script>unsafe()</script>", published_at: null }] }] : url.endsWith("/pilots/pilot-a") ? detail : [summary];
    return new Response(JSON.stringify(body));
  });
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter><RecordedPilots /></MemoryRouter>);
  expect(await screen.findByText("AI-only pilot")).toBeTruthy();
  expect(screen.getByText("Human validation pending")).toBeTruthy();
  expect(screen.queryByText("Position bias is confounded with prompt version.")).toBeNull();
  expect(screen.getByRole("link", { name: /Experiments/ })).toBeTruthy();
  expect(fetch.mock.calls.some(([url]) => String(url).endsWith("/items"))).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Review sample" }));
  expect(await screen.findByText("Benchmark scope omitted")).toBeTruthy();
  expect(screen.getByText("<script>unsafe()</script>")).toBeTruthy();
  expect(document.querySelector("script")).toBeNull();
  expect(screen.queryByRole("link", { name: /Open original source/ })).toBeNull();
  expect(screen.getByRole("link", { name: /Open finding/ }).getAttribute("href")).toBe("/intel/insights/ins_saved");
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "unmatched" } });
  expect(screen.getByText("No reviewed items match these filters.")).toBeTruthy();
});

it("does not show another workspace's pilot when no recorded results are available", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("[]")));
  render(<MemoryRouter><RecordedPilots /></MemoryRouter>);
  expect(await screen.findByText("AI evaluation not recorded")).toBeTruthy();
  expect(screen.queryByText("AI-only pilot")).toBeNull();
});


it("places the prompt comparison in experiments without repeating research quality metrics", async () => {
  vi.stubGlobal("fetch", vi.fn(async (input: string) => new Response(JSON.stringify(String(input).endsWith("/pilots/pilot-a") ? detail : [summary]))));
  render(<MemoryRouter><RecordedPilots view="experiments" /></MemoryRouter>);
  expect(await screen.findByText("AI-only offline experiment")).toBeTruthy();
  expect(screen.getByText("Evaluated · not promoted")).toBeTruthy();
  expect(screen.getByText("Position bias is confounded with prompt version.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Review sample" })).toBeNull();
  expect(screen.queryByText("Fully supported · random accepted")).toBeNull();
});

it("keeps old pilot links on the existing Research usefulness tab with separate human review", async () => {
  vi.stubGlobal("fetch", vi.fn(async (input: string) => {
    const url = String(input);
    return new Response(JSON.stringify(url.endsWith("/pilots/pilot-a") ? detail : url.endsWith("/pilots") ? [summary] : { evals: [], trials: [], scorecards: [] }));
  }));
  render(<MemoryRouter initialEntries={["/admin/evals?tab=pilots"]}><Quality /></MemoryRouter>);
  expect(await screen.findByText("AI-only pilot")).toBeTruthy();
  expect(screen.getByRole("tab", { name: "Research usefulness" }).getAttribute("aria-selected")).toBe("true");
  expect(screen.queryByRole("tab", { name: "Recorded pilots" })).toBeNull();
  expect(screen.getByText("Human review area")).toBeTruthy();
});
