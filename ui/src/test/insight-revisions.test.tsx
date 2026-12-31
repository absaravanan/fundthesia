import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Insight from "../pages/intel/Insight";

vi.mock("../context", () => ({ useApp: () => ({ audience: "investment", asOf: null, tokenValue: "test", me: { user_id: "author", role: "admin" }, readOnly: false, isOperator: true, toast: vi.fn() }) }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const insight = { id: "original", revision: 1, status: "published", claim: "A synthetic source-backed announcement", published_by: { user_id: "author" } };

it("warns when an old published insight has a newer retraction and links the latest revision", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ insight, revisions: [{ id: "original", revision: 1 }, { id: "retracted", revision: 2, change_kind: "retraction" }] }))));
  render(<MemoryRouter initialEntries={["/intel/insight/original"]}><Routes><Route path="/intel/insight/:id" element={<Insight />} /></Routes></MemoryRouter>);
  expect(await screen.findByText(/You are viewing an earlier revision/)).toBeTruthy();
  expect(screen.getByText(/Revision 2 \(retraction\)/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "View latest revision →" }).getAttribute("href")).toBe("/intel/insight/retracted");
  expect(screen.queryByRole("button", { name: "Retract insight" })).toBeNull();
});

it("opens the new retraction after publishing instead of leaving the old published revision on screen", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => new Response(JSON.stringify(options?.method === "POST" && url.endsWith("/retract") ? { insight_id: "retracted", revision: 2, status: "retracted" } : { insight }))));
  render(<MemoryRouter initialEntries={["/intel/insight/original"]}><Routes><Route path="/intel/insight/original" element={<Insight />} /><Route path="/intel/insight/retracted" element={<h1>Retraction confirmed</h1>} /></Routes></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Retract insight" }));
  fireEvent.change(screen.getByLabelText("Public reason"), { target: { value: "Synthetic test research has been withdrawn." } });
  fireEvent.click(screen.getByRole("button", { name: "Publish retraction" }));
  await screen.findByRole("heading", { name: "Retraction confirmed" });
  expect(screen.queryByText(insight.claim)).toBeNull();
});

it("clears the previous insight's open retraction form when navigating to another insight", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify({ insight: { ...insight, id: url.includes("/other") ? "other" : "original", claim: url.includes("/other") ? "Other research announcement" : insight.claim } }))));
  const { Link } = await import("react-router");
  render(<MemoryRouter initialEntries={["/intel/insight/original"]}><Link to="/intel/insight/other">Other insight</Link><Routes><Route path="/intel/insight/:id" element={<Insight />} /></Routes></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Retract insight" }));
  fireEvent.change(screen.getByLabelText("Public reason"), { target: { value: "Reason applying only to the original research." } });
  fireEvent.click(screen.getByRole("link", { name: "Other insight" }));
  await screen.findByRole("heading", { name: "Other research announcement" });
  expect(screen.queryByLabelText("Public reason")).toBeNull();
  expect(screen.queryByRole("button", { name: "Publish retraction" })).toBeNull();
});
