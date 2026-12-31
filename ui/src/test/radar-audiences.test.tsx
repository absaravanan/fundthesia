import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Radar from "../pages/intel/Radar";
let presentation = "generic";
vi.mock("../context", () => ({ useApp: () => ({ audience: "legal", configuration: { settings: { audiences: [{ id: "legal", name: "Legal team", presentation, model_comparisons: presentation === "technical", lanes: {} }] } } }) }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); presentation = "generic"; });
it("loads audience-scoped trends without duplicating the feed or showing technical comparisons", async () => {
  const fetch = vi.fn(async (_url: string) => new Response(JSON.stringify({ trends: [{ theme: "regulation", entities: ["company:acme", "company:beta"], findings: [{ id: "one", claim: "Rule changed" }], z: 3 }] })));
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter><Radar /></MemoryRouter>);
  await screen.findByRole("heading", { name: "Regulation" });
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(String(fetch.mock.calls[0][0])).toContain("audience=legal");
  expect(screen.queryByRole("button", { name: "Model comparisons" })).toBeNull();
  expect(screen.getByRole("link", { name: "Rule changed" }).getAttribute("href")).toBe("/intel/insight/one");
});
it("does not claim an empty comparison beats or holds against a baseline", async () => {
  presentation = "technical";
  vi.stubGlobal("fetch", vi.fn(async (_url: string) => new Response(JSON.stringify({ trends: [], frontier: { points: [], stack: [], beats_stack: [] } }))));
  render(<MemoryRouter><Radar /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Model comparisons" }));
  await screen.findByText(/No comparable baseline is available/);
  expect(screen.queryByText(/outperforms/)).toBeNull();
});
it("compares recorded alternatives only with a populated, comparable baseline", async () => {
  presentation = "technical";
  vi.stubGlobal("fetch", vi.fn(async (_url: string) => new Response(JSON.stringify({ trends: [], frontier: { comparison_digest: "same-protocol", benchmark: "coding", points: [{ id: "baseline", score: 50, usd_per_mtok: 2, in_stack: true }, { id: "alternative", score: 60, usd_per_mtok: 1 }], beats_stack: [{ model: "alternative" }] } }))));
  render(<MemoryRouter><Radar /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Model comparisons" }));
  await screen.findByText(/Alternatives outperform/);
  expect(screen.getByRole("cell", { name: "baseline" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "alternative" })).toBeTruthy();
});
