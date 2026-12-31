import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Today from "../pages/intel/Today";
import Insight from "../pages/intel/Insight";
import Book from "../pages/intel/Book";
import Position from "../pages/intel/Position";
import Reports from "../pages/intel/Reports";
import Report from "../pages/intel/Report";
import { useHotkeys } from "../hooks";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
it.each(["click", "keyboard"])("returns from an insight to the same feed filters, window and sort (%s)", async (method) => {
  const card = { id: "insight", claim: "A verifiable compute contract", type: "compute_deal", tier: "high", entities: [] };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(url.includes("/feed?") ? { insights: [card] } : url.includes("/insights/") ? { insight: card } : {}))));
  render(<MemoryRouter initialEntries={["/intel?tier=high&days=14&sort=recent"]}><Routes><Route path="/intel" element={<Today />} /><Route path="/intel/insight/:id" element={<Insight />} /></Routes></MemoryRouter>);
  const claim = await screen.findByRole("link", { name: card.claim });
  if (method === "click") fireEvent.click(claim); else fireEvent.keyDown(document, { key: "o" });
  await screen.findByRole("heading", { name: card.claim });
  fireEvent.click(screen.getByRole("link", { name: "Overview" }));
  await screen.findByRole("link", { name: card.claim });
  expect(screen.getByLabelText("Priority").getAttribute("data-value")).toBe("high");
  expect(screen.getByLabelText("Window").getAttribute("data-value")).toBe("14");
  expect(screen.getByLabelText("Sort").getAttribute("data-value")).toBe("recent");
});
it("returns from a report to the same type, audience and since filters", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(url.includes("/reports?") ? [{ id: "memo", title: "Research memo", kind: "memo" }] : { id: "memo", title: "Research memo", body: "Memo contents" }))));
  render(<MemoryRouter initialEntries={["/intel/reports?kind=memo&audience=investment&since=2026-11-01"]}><Routes><Route path="/intel/reports" element={<Reports />} /><Route path="/intel/reports/:id" element={<Report />} /></Routes></MemoryRouter>);
  fireEvent.click(await screen.findByRole("link", { name: "Research memo" }));
  await screen.findByText("Memo contents");
  fireEvent.click(screen.getByRole("link", { name: "← Reports" }));
  await screen.findByRole("link", { name: "Research memo" });
  expect(screen.getByLabelText("Type").getAttribute("data-value")).toBe("memo");
  expect(screen.getByLabelText("Audience").getAttribute("data-value")).toBe("investment");
  expect((screen.getByLabelText("Since date") as HTMLInputElement).value).toBe("2026-11-01");
  fireEvent.input(screen.getByLabelText("Since date"), { target: { value: "2026-11-02" } });
  await waitFor(() => expect(fetch).toHaveBeenCalledWith(expect.stringContaining("since=2026-11-02"), expect.anything()));
});
it("returns from a position with its fund, sort and exposure-map selection", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(url.includes("/book?") ? {
    funds: [{ id: "fund:one", name: "First fund" }], positions: [{ ticker: "AAA", weight: .1 }, { ticker: "BBB", weight: .2 }]
  } : { ticker: "AAA", held: true, weight: .1, exposure: [] }))));
  render(<MemoryRouter initialEntries={["/intel/book?fund=fund%3Aone&sort=ticker%3Aasc&selected=BBB"]}><Routes><Route path="/intel/book" element={<Book />} /><Route path="/intel/book/:ticker" element={<Position />} /></Routes></MemoryRouter>);
  fireEvent.click(await screen.findByRole("link", { name: "AAA" }));
  await screen.findByRole("heading", { name: "AAA" });
  fireEvent.click(screen.getByRole("link", { name: "← Portfolio" }));
  await screen.findByRole("heading", { name: "Exposure map · BBB" });
  expect(screen.getByRole("combobox", { name: "Fund" }).textContent).toContain("First fund");
  expect(screen.getByRole("columnheader", { name: /Ticker/ }).getAttribute("aria-sort")).toBe("ascending");
});
it("does not hijack Enter on buttons or links and suspends feed shortcuts during approval", () => {
  const open = vi.fn(), move = vi.fn();
  function Keys() { useHotkeys({ Enter: open, j: move }); return <><button>Useful</button><a href="#source">Source</a><div tabIndex={-1}>Card</div><div data-testid="approval" /></>; }
  render(<Keys />);
  fireEvent.keyDown(screen.getByRole("button"), { key: "Enter" });
  fireEvent.keyDown(screen.getByRole("link"), { key: "Enter" });
  expect(open).not.toHaveBeenCalled();
  fireEvent.keyDown(screen.getByText("Card"), { key: "Enter" });
  expect(open).toHaveBeenCalledTimes(1);
  screen.getByTestId("approval").setAttribute("data-modal-open", "");
  fireEvent.keyDown(document, { key: "j" });
  expect(move).not.toHaveBeenCalled();
});
