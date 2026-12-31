import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { TopBar } from "../layout/WorkspaceControls";
import { setApiAsOf } from "../api";

const state = vi.hoisted(() => ({ audience: "investment", asOf: null as string | null, tokenValue: "test", me: { user_id: "alice", workspace_id: "frontier", role: "analyst" }, setAsOf: vi.fn(), setAudience: vi.fn() }));
vi.mock("../context", () => ({ useApp: () => state }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); setApiAsOf(null); state.asOf = null; state.tokenValue = "test"; });
function Location() { const location = useLocation(); return <output aria-label="Destination">{location.pathname}</output>; }
function open() {
  const view = render(<MemoryRouter><TopBar /><Location /></MemoryRouter>);
  act(() => { window.dispatchEvent(new Event("fi:search")); });
  return view;
}
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const research = { entities: [{ id: "lab:first", kind: "lab", name: "First company" }], insights: [{ id: "chosen", claim: "Chosen insight", tier: "high" }] };
const type = (q: string) => fireEvent.change(screen.getByRole("combobox", { name: "Search" }), { target: { value: q } });

it("lets a focused result handle Enter instead of opening the first result", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => json(url.includes("/intel/search") ? research : [])));
  open(); type("company");
  const selected = await screen.findByRole("link", { name: /Chosen insight/ });
  fireEvent.focus(selected);
  fireEvent.keyDown(selected, { key: "Enter" });
  expect(screen.getByLabelText("Destination").textContent).toBe("/");
  fireEvent.click(selected);
  expect(screen.getByLabelText("Destination").textContent).toBe("/intel/insight/chosen");
  expect(screen.queryByRole("dialog", { name: "Search" })).toBeNull();
});

it("opens the arrow-selected result from the search input and exposes its active option", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => json(url.includes("/intel/search") ? research : [])));
  open(); type("company"); await screen.findByRole("link", { name: /Chosen insight/ });
  const input = screen.getByRole("combobox", { name: "Search" });
  fireEvent.keyDown(input, { key: "ArrowDown" });
  expect(document.getElementById(input.getAttribute("aria-activedescendant")!)?.getAttribute("aria-selected")).toBe("true");
  fireEvent.keyDown(input, { key: "Enter" });
  expect(screen.getByLabelText("Destination").textContent).toBe("/intel/insight/chosen");
});

it("keeps successful chat results when research search fails and retries the failed search", async () => {
  let fail = true;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("/intel/search")
    ? fail ? json({ detail: "Temporary research outage" }, 503) : json(research)
    : json(url.includes("/conversations") ? [{ id: "saved/chat?one", title: "Saved chat" }] : {})));
  open(); type("company");
  expect(screen.getByText("Searching…").getAttribute("role")).toBe("status");
  expect((await screen.findByRole("alert")).textContent).toContain("Research search failed");
  expect(screen.getByRole("link", { name: /Saved chat/ }).getAttribute("href")).toBe("/intel/ask/saved%2Fchat%3Fone");
  expect(screen.queryByText("No matches.")).toBeNull();
  fail = false; fireEvent.click(screen.getByRole("button", { name: "Retry search" }));
  expect(document.activeElement).toBe(screen.getByRole("combobox", { name: "Search" }));
  await screen.findByRole("link", { name: /Chosen insight/ });
  expect(screen.queryByRole("alert")).toBeNull();
});

it("distinguishes failed services from a successful search with no matches", async () => {
  let fail = true;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("/intel/search") || url.includes("/conversations")
    ? fail ? json({ detail: "Temporary outage" }, 503) : json(url.includes("/conversations") ? [] : {}) : json({})));
  open(); type("missing");
  await screen.findByRole("alert");
  expect(screen.queryByText("No matches.")).toBeNull();
  fail = false; fireEvent.click(screen.getByRole("button", { name: "Retry search" }));
  await screen.findByText("No matches.");
  expect(screen.queryByRole("alert")).toBeNull();
});

it("ignores an older query response after the user changes the search", async () => {
  let finish: (response: Response) => void = () => {};
  let started = false;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("/intel/search")
    ? url.includes("q=older") ? new Promise<Response>((resolve) => { started = true; finish = resolve; }) : json({ insights: [{ id: "new", claim: "New query result" }] })
    : json([])));
  open(); type("older"); await waitFor(() => expect(started).toBe(true));
  type("newer"); await screen.findByRole("link", { name: /New query result/ });
  await act(async () => finish(json({ insights: [{ id: "old", claim: "Old query result" }] })));
  expect(screen.queryByRole("link", { name: /Old query result/ })).toBeNull();
  expect(screen.getByRole("link", { name: /New query result/ })).toBeTruthy();
});

it("refreshes an open query on replay or account-context changes without showing old results", async () => {
  const fetch = vi.fn(async (url: string) => json(url.includes("/intel/search") ? { insights: [{ id: url.includes("as_of=") ? "past" : "live", claim: url.includes("as_of=") ? "Historical result" : "Live result" }] } : []));
  vi.stubGlobal("fetch", fetch);
  const view = open(); type("company"); await screen.findByRole("link", { name: /Live result/ });
  state.asOf = "2026-11-02T00:00:00Z"; setApiAsOf(state.asOf);
  view.rerender(<MemoryRouter><TopBar /><Location /></MemoryRouter>);
  expect(screen.queryByRole("link", { name: /Live result/ })).toBeNull();
  await screen.findByRole("link", { name: /Historical result/ });
  const before = fetch.mock.calls.filter(([url]) => url.includes("/intel/search")).length;
  state.tokenValue = "different-account";
  view.rerender(<MemoryRouter><TopBar /><Location /></MemoryRouter>);
  await waitFor(() => expect(fetch.mock.calls.filter(([url]) => url.includes("/intel/search"))).toHaveLength(before + 1));
});
