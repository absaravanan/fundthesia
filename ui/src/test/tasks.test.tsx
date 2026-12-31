import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Tasks from "../pages/system/Tasks";
import Report from "../pages/intel/Report";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); });
it("updates an open task from queued to completed without reloading the page", async () => {
  let reads = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(/\/system\/tasks(?:\?|$)/.test(url) ? [] :
    ++reads === 1 ? { id: "bg-test", status: "queued" } : { id: "bg-test", status: "succeeded", result: { answer: "Research completed with evidence" }, workflow_run_id: "run-test" }))));
  render(<MemoryRouter initialEntries={["/admin/tasks/bg-test"]}><Routes><Route path="/admin/tasks/:id" element={<Tasks />} /></Routes></MemoryRouter>);
  await screen.findByText(/Waiting for a worker/);
  await screen.findByText("Research completed with evidence", {}, { timeout: 4000 });
  expect(screen.getByRole("link", { name: "View run trace" }).getAttribute("href")).toBe("/admin/runs/run-test");
  expect(screen.queryByText(/Waiting for a worker/)).toBeNull();
});
it("shows a blocked report's actual lint problems", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ id: "memo", title: "Compute memo", status: "blocked", kind: "memo", body: "Research could not complete", lint: { problems: ["Missing evidence for the main claim"] } }))));
  render(<MemoryRouter initialEntries={["/intel/reports/memo"]}><Routes><Route path="/intel/reports/:id" element={<Report />} /></Routes></MemoryRouter>);
  await screen.findByText("Missing evidence for the main claim");
  expect(screen.getByRole("alert").textContent).toContain("Research checks did not pass");
});

it("labels a personal report as private and preserves an unfamiliar audience name", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ id: "private-memo", title: "Personal research", body: "Synthetic research", visibility: "private", audience: "Credit committee" }))));
  render(<MemoryRouter initialEntries={["/intel/reports/private-memo"]}><Routes><Route path="/intel/reports/:id" element={<Report />} /></Routes></MemoryRouter>);
  await screen.findByText("Private research · Only you can access this report.");
  expect(screen.getByText("· Credit committee")).toBeTruthy();
  expect(screen.queryByText("· Investment")).toBeNull();
});

it("requests task cancellation only once while the response is pending", async () => {
  let finish!: (response: Response) => void;
  const fetch = vi.fn(async (_url: string, options?: RequestInit) => options?.method === "POST" ? new Promise<Response>((resolve) => { finish = resolve; }) : new Response(JSON.stringify([{ id: "cancel-task", status: "running" }])));
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter><Tasks /></MemoryRouter>);
  const cancel = await screen.findByRole("button", { name: /^Cancel$/ });
  fireEvent.click(cancel); fireEvent.click(cancel);
  expect(fetch.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
  expect((screen.getByRole("button", { name: "Requesting…" }) as HTMLButtonElement).disabled).toBe(true);
  await act(async () => { finish(new Response(JSON.stringify({ cancelled: true }))); });
});

it("cancels a task directly from its detail even when it is absent from the recent list", async () => {
  let status = "queued";
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (options?.method === "POST") { status = "cancelled"; return new Response(JSON.stringify({ cancelled: true })); }
    return new Response(JSON.stringify(url.includes("/system/tasks?") ? [] : { id: "older", status, kind: "tool" }));
  }));
  render(<MemoryRouter initialEntries={["/admin/tasks/older"]}><Routes><Route path="/admin/tasks/:id" element={<Tasks />} /></Routes></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Cancel this task" }));
  await screen.findByText("cancelled");
  expect(screen.queryByRole("button", { name: "Cancel this task" })).toBeNull();
});

it("refreshes the selected task as well as the list after a detail load failure", async () => {
  let reads = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("/system/tasks?") ? new Response("[]") : ++reads === 1
    ? new Response(JSON.stringify({ detail: "Task temporarily unavailable" }), { status: 503 })
    : new Response(JSON.stringify({ id: "recover", status: "succeeded", result: { answer: "Recovered task details" } }))));
  render(<MemoryRouter initialEntries={["/admin/tasks/recover"]}><Routes><Route path="/admin/tasks/:id" element={<Tasks />} /></Routes></MemoryRouter>);
  await screen.findByRole("button", { name: "Retry loading task" });
  fireEvent.click(screen.getByRole("button", { name: "↻ Refresh" }));
  await screen.findByText("Recovered task details");
});

it("keeps polling an active task after a transient failure and stops at completion", async () => {
  vi.useFakeTimers();
  let reads = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("/system/tasks?") ? new Response("[]") : ++reads === 2
    ? new Response(JSON.stringify({ detail: "Task service unavailable" }), { status: 503 })
    : new Response(JSON.stringify({ id: "recover", status: reads === 1 ? "queued" : "succeeded", result: reads > 2 ? { answer: "Automatically recovered task" } : null }))));
  render(<MemoryRouter initialEntries={["/admin/tasks/recover"]}><Routes><Route path="/admin/tasks/:id" element={<Tasks />} /></Routes></MemoryRouter>);
  await act(async () => {});
  expect(screen.getByText(/Waiting for a worker/)).toBeTruthy();
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(screen.getByRole("button", { name: "Retry loading task" })).toBeTruthy();
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(screen.getByText("Automatically recovered task")).toBeTruthy();
  await act(async () => vi.advanceTimersByTimeAsync(6000));
  expect(reads).toBe(3);
});

it("stops automatic task reads after access is denied", async () => {
  vi.useFakeTimers();
  let reads = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("/system/tasks?") ? new Response("[]") : ++reads === 1
    ? new Response(JSON.stringify({ id: "denied", status: "queued" })) : new Response(JSON.stringify({ detail: "Task not found" }), { status: 404 })));
  render(<MemoryRouter initialEntries={["/admin/tasks/denied"]}><Routes><Route path="/admin/tasks/:id" element={<Tasks />} /></Routes></MemoryRouter>);
  await act(async () => {});
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(screen.getByRole("button", { name: "Retry loading task" })).toBeTruthy();
  await act(async () => vi.advanceTimersByTimeAsync(6000));
  expect(reads).toBe(2);
});
