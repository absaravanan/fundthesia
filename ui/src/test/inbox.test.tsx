import { chooseSelect, openSelect } from "./select-helpers";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Inbox from "../pages/intel/Inbox";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
it("opens stored notifications with legacy, external and malformed links", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    items: [{ notification_id: "old", title: "Saved notification", body: "Research is ready", created_at: "2026-11-15T12:00:00Z", read_at: null,
      data: { links: [{ href: "/system/runs", label: "Runs" }, { url: "#/admin/connectors", label: "Connectors" },
        { url: "https://example.com/research", label: "Source" }, {}, null, { url: 42 }, { url: "javascript:alert(1)" }, { url: "//example.com" }] } },
      { notification_id: "empty", title: "No payload", body: "Still readable", created_at: "2026-11-15T12:00:00Z", data: null }], total: 2, unread: 2
  }))));
  render(<MemoryRouter><Inbox /></MemoryRouter>);
  await screen.findByRole("heading", { name: /Saved notification/ });
  expect(screen.getByRole("link", { name: "Runs" }).getAttribute("href")).toBe("/intel/runs");
  expect(screen.getByRole("link", { name: "Connectors Console" }).getAttribute("href")).toBe("/admin/connectors");
  expect(screen.getByRole("link", { name: "Source" }).getAttribute("rel")).toContain("noopener");
  expect(screen.getAllByRole("link")).toHaveLength(3);
  expect(screen.getByText("Still readable")).toBeTruthy();
});

const note = (id: string) => ({ notification_id: id, title: id, body: "Synthetic notification", created_at: "2026-11-15T12:00:00Z", read_at: null, data: null });
function Location() { const location = useLocation(); return <output aria-label="Current URL">{location.search}</output>; }

it("returns to the previous page when marking the final unread item read, preserving filters", async () => {
  let read = false;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (options?.method === "PATCH") { read = true; return new Response(JSON.stringify({ ok: true })); }
    const last = url.includes("offset=50");
    return new Response(JSON.stringify({ items: last ? (read ? [] : [note("Last unread")]) : [note("Previous page")], total: read ? 50 : 51, unread: read ? 50 : 51 }));
  }));
  render(<MemoryRouter initialEntries={["/intel/inbox?status=unread&offset=50&keep=yes"]}><Inbox /><Location /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Mark read" }));
  await screen.findByRole("heading", { name: /Previous page/ });
  expect(screen.queryByText("No notifications.")).toBeNull();
  expect(screen.getByLabelText("Current URL").textContent).toContain("status=unread");
  expect(screen.getByLabelText("Current URL").textContent).toContain("keep=yes");
  expect(screen.getByLabelText("Current URL").textContent).not.toContain("offset=50");
  expect((screen.getByRole("button", { name: "Previous" }) as HTMLButtonElement).disabled).toBe(true);
});

it("prevents conflicting receipt changes until the updated feed arrives", async () => {
  let finishPatch: (response: Response) => void = () => {};
  let finishFeed: (response: Response) => void = () => {};
  let gets = 0;
  const fetch = vi.fn(async (_url: string, options?: RequestInit) => options?.method === "PATCH"
    ? new Promise<Response>((resolve) => { finishPatch = resolve; })
    : ++gets === 1 ? new Response(JSON.stringify({ items: [note("Pending note")], total: 1, unread: 1 }))
      : new Promise<Response>((resolve) => { finishFeed = resolve; }));
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter><Inbox /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Mark read" }));
  fireEvent.click(screen.getByRole("button", { name: "Archive" }));
  expect(fetch.mock.calls.filter(([, options]) => options?.method === "PATCH")).toHaveLength(1);
  await act(async () => finishPatch(new Response(JSON.stringify({ ok: true }))));
  expect((screen.getByRole("button", { name: "Archive" }) as HTMLButtonElement).disabled).toBe(true);
  await act(async () => finishFeed(new Response(JSON.stringify({ items: [{ ...note("Pending note"), read_at: "2026-11-16T00:00:00Z" }], total: 1, unread: 0 }))));
  expect((screen.getByRole("button", { name: "Archive" }) as HTMLButtonElement).disabled).toBe(false);
  expect(screen.getByRole("button", { name: "Mark unread" })).toBeTruthy();
});

it("retains the archived filter on reload and resets pagination when changing it", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ items: [note("Saved archive")], total: 60, unread: 0 }))));
  render(<MemoryRouter initialEntries={["/intel/inbox?status=archived&offset=50&keep=yes"]}><Inbox /><Location /></MemoryRouter>);
  await screen.findByText(/Saved archive/);
  expect(screen.getByLabelText("Notification filter").getAttribute("data-value")).toBe("archived");
  expect(screen.getByRole("button", { name: "Restore" })).toBeTruthy();
  chooseSelect(screen.getByLabelText("Notification filter"), "unread");
  expect(screen.getByLabelText("Current URL").textContent).toContain("status=unread");
  expect(screen.getByLabelText("Current URL").textContent).toContain("keep=yes");
  expect(screen.getByLabelText("Current URL").textContent).not.toContain("offset");
});

it("explains when a receipt saved but refresh failed and offers a retry", async () => {
  let gets = 0;
  vi.stubGlobal("fetch", vi.fn(async (_url: string, options?: RequestInit) => options?.method === "PATCH"
    ? new Response(JSON.stringify({ ok: true }))
    : ++gets === 2 ? new Response(JSON.stringify({ detail: "Service unavailable" }), { status: 503 })
      : new Response(JSON.stringify({ items: [note("Refresh recovery")], total: 1, unread: 1 }))));
  render(<MemoryRouter><Inbox /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Mark read" }));
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", expect.stringContaining("Notification saved"));
  fireEvent.click(screen.getByRole("button", { name: "Retry loading inbox" }));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  expect(gets).toBe(3);
});

it("does not let an older refresh undo a newer notification update", async () => {
  const refreshes: ((response: Response) => void)[] = [];
  let gets = 0;
  const a = note("Receipt A"), b = note("Receipt B");
  vi.stubGlobal("fetch", vi.fn(async (_url: string, options?: RequestInit) => options?.method === "PATCH"
    ? new Response(JSON.stringify({ ok: true }))
    : ++gets === 1 ? new Response(JSON.stringify({ items: [a, b], total: 2, unread: 2 }))
      : new Promise<Response>((resolve) => { refreshes.push(resolve); })));
  render(<MemoryRouter><Inbox /></MemoryRouter>);
  const first = (await screen.findByRole("heading", { name: /Receipt A/ })).closest("article")!;
  const second = screen.getByRole("heading", { name: /Receipt B/ }).closest("article")!;
  fireEvent.click(within(first).getByRole("button", { name: "Mark read" }));
  await waitFor(() => expect(refreshes).toHaveLength(1));
  fireEvent.click(within(second).getByRole("button", { name: "Mark read" }));
  await waitFor(() => expect(refreshes).toHaveLength(2));
  const read = "2026-11-16T00:00:00Z";
  await act(async () => refreshes[1](new Response(JSON.stringify({ items: [{ ...a, read_at: read }, { ...b, read_at: read }], total: 2, unread: 0 }))));
  await act(async () => refreshes[0](new Response(JSON.stringify({ items: [{ ...a, read_at: read }, b], total: 2, unread: 1 }))));
  expect(screen.queryByRole("button", { name: "Mark read" })).toBeNull();
  expect(screen.getAllByRole("button", { name: "Mark unread" })).toHaveLength(2);
});

it("opens an older watch alert at the linked watch's current state", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ items: [{ ...note("Older watch alert"), source_kind: "watch", source_ref: "watch-reopened", data: { links: [{ label: "View watch conditions", url: "/intel/watch?status=confirmed,refuted" }] } }], total: 1, unread: 1 }))));
  render(<MemoryRouter><Inbox /></MemoryRouter>);
  const link = await screen.findByRole("link", { name: "View watch conditions" });
  expect(link.getAttribute("href")).toBe("/intel/watch?status=all&watch_id=watch-reopened");
});
