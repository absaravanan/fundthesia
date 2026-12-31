import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Library from "../pages/admin/Library";
import Collection from "../pages/admin/Collection";

vi.mock("../context", () => ({ useApp: () => ({ tokenValue: "admin", me: { permissions: ["console:manage_knowledge", "console:view_requests"] }, toast: vi.fn() }) }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const json = (value: unknown) => new Response(JSON.stringify(value));
function delayed() { let resolve!: (value: Response) => void; const promise = new Promise<Response>((done) => { resolve = done; }); return { promise, resolve }; }
function library() { render(<MemoryRouter initialEntries={["/library/documents"]}><Routes><Route path="/library/:section" element={<Library />} /></Routes></MemoryRouter>); }
it("keeps the most recent library selection when item responses arrive backwards and cancels pending opens", async () => {
  const a = delayed(), b = delayed(), c = delayed();
  let opens = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("?kind=") ? json([{ id: "a", title: "First" }, { id: "b", title: "Second" }]) : ++opens === 1 ? a.promise : opens === 2 ? b.promise : c.promise));
  library();
  const buttons = await screen.findAllByRole("button", { name: "Open" });
  fireEvent.click(buttons[0]); fireEvent.click(buttons[1]);
  await act(async () => { b.resolve(json({ id: "b", title: "Second", text: "Second body" })); });
  await screen.findByText("Second body");
  await act(async () => { a.resolve(json({ id: "a", title: "First", text: "Wrong body" })); });
  expect(screen.queryByText("Wrong body")).toBeNull();
  fireEvent.click(buttons[0]); fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  await act(async () => { c.resolve(json({ id: "a", title: "First", text: "Cancelled body" })); });
  expect(screen.queryByText("Cancelled body")).toBeNull();
});
it("discards content search results after the query changes and explains title misses", async () => {
  const search = delayed();
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("/search?") ? search.promise : json([{ id: "a", title: "First" }])));
  library(); await screen.findByText("First");
  fireEvent.change(screen.getByLabelText("Search library"), { target: { value: "original" } });
  fireEvent.click(screen.getByRole("button", { name: "Search content" }));
  fireEvent.change(screen.getByLabelText("Search library"), { target: { value: "different" } });
  await act(async () => { search.resolve(json([{ id: "passage", item_id: "a", title: "Stale result", text: "Wrong passage", score: .5, embedding_model: "hash-384" }])); });
  expect(screen.queryByText("Wrong passage")).toBeNull();
  expect(screen.getByText("No matching titles.")).toBeTruthy();
});
it("keeps request messages with their selected conversation and ignores responses after closing", async () => {
  const a = delayed(), b = delayed(), c = delayed(); let opens = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/admin/requests") ? json([{ id: "a", title: "First chat" }, { id: "b", title: "Second chat" }]) : ++opens === 1 ? a.promise : opens === 2 ? b.promise : c.promise));
  render(<MemoryRouter initialEntries={["/admin/requests"]}><Routes><Route path="/admin/:page" element={<Collection />} /></Routes></MemoryRouter>);
  const buttons = await screen.findAllByRole("button", { name: "View" });
  fireEvent.click(buttons[0]); fireEvent.click(buttons[1]);
  await act(async () => { b.resolve(json([{ id: "mb", role: "user", content: "Correct second message" }])); });
  await screen.findByText("Correct second message");
  await act(async () => { a.resolve(json([{ id: "ma", role: "user", content: "Wrong first message" }])); });
  expect(screen.queryByText("Wrong first message")).toBeNull();
  expect(within(screen.getByText("Correct second message").closest(".panel")!).getByRole("heading").textContent).toBe("Second chat");
  fireEvent.click(buttons[0]); fireEvent.click(screen.getByRole("button", { name: "Close" }));
  await act(async () => { c.resolve(json([{ id: "ma", content: "Closed message" }])); });
  expect(screen.queryByText("Closed message")).toBeNull();
});
