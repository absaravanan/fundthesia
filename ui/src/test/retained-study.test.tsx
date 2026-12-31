import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { RetainedStudy } from "../components/investments/RetainedStudy";
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const record = { id: "audit", recorded_at: "2026-11-29T10:00:00Z", fingerprint: "hash", source_artifact: "eval/backtest/results.json", source_sha256: "hash", integrity_verified: true, study: { kind: "forecast", title: "Backtest readiness", status: "not_evaluated", method: "Count retained data", evaluator_type: "code", summary: "No retained market prices", metrics: [{ label: "Return", value: "Not measured", detail: "Outcome data missing" }], limitations: ["No predictive accuracy established"], tables: [], details: {}, input_hashes: {} } };
it("shows coverage audits without presenting fabricated outcome scores", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([record]))));
  render(<RetainedStudy kind="forecast" />);
  expect(await screen.findByText("Code-based coverage audit")).toBeTruthy();
  expect(screen.getByText("not evaluated")).toBeTruthy();
  expect(screen.getByText("Not measured")).toBeTruthy();
  expect(screen.queryByText("0%")).toBeNull();
});
it("labels AI proxies separately from human workflow measurements and escapes source text", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([{ ...record, study: { ...record.study, kind: "workflow", evaluator_type: "ai", summary: "<script>unsafe</script>" } }]))));
  const { container } = render(<RetainedStudy kind="workflow" />);
  expect(await screen.findByText("AI-only proxy evaluation")).toBeTruthy();
  expect(screen.getByText("<script>unsafe</script>")).toBeTruthy();
  expect(container.querySelector("script")).toBeNull();
});
it("distinguishes retrospective simulations from coverage audits and advance forecasts", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([{ ...record, study: { ...record.study, status: "retrospective_completed", evaluator_type: "ai", summary: "Signals reconstructed after events; no live forecasting claim." } }]))));
  render(<RetainedStudy kind="forecast" />);
  expect(await screen.findByText("Retrospective simulation · not live forecasts")).toBeTruthy();
  expect(screen.queryByText("Code-based coverage audit")).toBeNull();
  expect(screen.queryByText("AI-only proxy evaluation")).toBeNull();
});
it("identifies the old missing-data audit as historical when a simulation is present", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([
    { ...record, id: "sim", study: { ...record.study, status: "retrospective_completed", evaluator_type: "ai" } },
    { ...record, study: { ...record.study, status: "blocked_missing_data" } },
  ]))));
  render(<RetainedStudy kind="forecast" />);
  expect(await screen.findByText(/Earlier audit snapshot, recorded before public price retrieval/)).toBeTruthy();
});
