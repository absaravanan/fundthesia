import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Watch from "../pages/intel/Watch";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("distinguishes private watches from shared follow-ups and prevents duplicate rule submissions", async () => {
  let finish: (response: Response) => void = () => {};
  const fetch = vi.fn(async (_url: string, options?: RequestInit) => options?.method === "POST"
    ? new Promise<Response>((resolve) => { finish = resolve; })
    : new Response(JSON.stringify([{ id: "private", text: "Personal condition", owner: "alice" }, { id: "shared", text: "Shared milestone", owner: null }])));
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter><Watch /></MemoryRouter>);
  await screen.findByText("Personal condition");
  expect(screen.getByText("Private")).toBeTruthy();
  expect(screen.getByText("Shared")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Condition"), { target: { value: "New personal condition" } });
  fireEvent.click(screen.getByRole("button", { name: "Create" }));
  fireEvent.click(screen.getByRole("button", { name: "Creating…" }));
  expect(fetch.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
  expect((screen.getByRole("button", { name: "Creating…" }) as HTMLButtonElement).disabled).toBe(true);
  await act(async () => { finish(new Response(JSON.stringify({ id: "created" }))); });
  expect((screen.getByLabelText("Condition") as HTMLInputElement).value).toBe("");
});

it("restores the saved due date after a failed update and blocks competing changes", async () => {
  let finish: (response: Response) => void = () => {};
  const fetch = vi.fn(async (_url: string, options?: RequestInit) => options?.method === "PATCH"
    ? new Promise<Response>((resolve) => { finish = resolve; })
    : new Response(JSON.stringify([{ id: "private", text: "Due date recovery", owner: "alice", status: "open", due_at: "2026-11-20T00:00:00Z" }])));
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter><Watch /></MemoryRouter>);
  await screen.findByText("Due date recovery");
  const due = screen.getAllByLabelText("Due date")[0] as HTMLInputElement;
  fireEvent.input(due, { target: { value: "2026-11-21" } });
  fireEvent.blur(due);
  expect((screen.getByLabelText("Change status") as HTMLButtonElement).disabled).toBe(true);
  fireEvent.blur(due);
  expect(fetch.mock.calls.filter(([, options]) => options?.method === "PATCH")).toHaveLength(1);
  await act(async () => { finish(new Response(JSON.stringify({ detail: "Update failed" }), { status: 503 })); });
  expect(due.value).toBe("2026-11-20");
  expect((screen.getByLabelText("Change status") as HTMLButtonElement).disabled).toBe(false);
});

it("retries a failed watch load without requiring a page reload", async () => {
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Service unavailable" }), { status: 503 }))
    .mockResolvedValueOnce(new Response(JSON.stringify([{ id: "recovered", text: "Recovered watch", status: "open" }]))));
  render(<MemoryRouter><Watch /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Retry loading watches" }));
  await screen.findByText("Recovered watch");
  expect(screen.queryByRole("button", { name: "Retry loading watches" })).toBeNull();
});

it("opens a linked watch regardless of status and can return to all watches", async () => {
  const fetch = vi.fn(async (_url: string) => new Response(JSON.stringify([{ id: "reopened", text: "Linked reopened watch", status: "open", owner: "alice" }])));
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter initialEntries={["/intel/watch?status=all&watch_id=reopened"]}><Watch /></MemoryRouter>);
  await screen.findByText("Linked reopened watch");
  expect(String(fetch.mock.calls[0]?.[0])).toContain("watch_id=reopened");
  fireEvent.click(screen.getByRole("button", { name: "Show all watches" }));
  await act(async () => {});
  expect(String(fetch.mock.calls.at(-1)?.[0])).not.toContain("watch_id");
  expect(screen.queryByText("Showing a linked watch.")).toBeNull();
});

it("explains missing historical state instead of showing current values or claiming there were no watches", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ items: [], history_unavailable: 2 }))));
  render(<MemoryRouter><Watch /></MemoryRouter>);
  await screen.findByText(/Historical state is unavailable for 2 watch conditions/);
  expect(screen.getByText("No recorded watch conditions with this status.")).toBeTruthy();
  expect(screen.queryByText("No watch conditions with this status.")).toBeNull();
});
