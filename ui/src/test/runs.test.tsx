import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Run from "../pages/system/Run";

const toast = vi.hoisted(() => vi.fn());
vi.mock("../context", () => ({ useApp: () => ({ tokenValue: "admin", readOnly: false, isOperator: true, toast }) }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); toast.mockClear(); });
function view() { render(<MemoryRouter initialEntries={["/admin/runs/test"]}><Routes><Route path="/admin/runs/:id" element={<Run />} /></Routes></MemoryRouter>); }
it("deduplicates resume requests and shows the accepted queued status", async () => {
  let finish!: (value: Response) => void, status = "failed";
  const fetch = vi.fn(async (url: string, options?: RequestInit) => options?.method === "POST" ? new Promise<Response>((resolve) => { finish = resolve; }) : url.endsWith("/events") ? new Response("") : new Response(JSON.stringify({ id: "test", status, steps: [] })));
  vi.stubGlobal("fetch", fetch); view();
  const resume = await screen.findByRole("button", { name: "▶ Resume" });
  fireEvent.click(resume); fireEvent.click(resume);
  expect(fetch.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
  expect((resume as HTMLButtonElement).disabled).toBe(true);
  await act(async () => { status = "queued"; finish(new Response(JSON.stringify({ resumed: "test", status }))); });
  await screen.findByText(/queued/);
  expect((resume as HTMLButtonElement).disabled).toBe(true);
});
it("recovers an open run through polling after the live stream fails", async () => {
  let reads = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/events") ? new Response("Stream offline", { status: 503 }) : url.includes("/stages/") ? new Response(JSON.stringify({ coverage: "unavailable", total: 0, retained: 0, records: [], notes: [], decision_counts: {}, attempts: [] })) : new Response(JSON.stringify({ id: "test", status: ++reads === 1 ? "running" : "succeeded", steps: [{ step: "collect", status: reads === 1 ? "running" : "succeeded" }] }))));
  vi.spyOn(console, "warn").mockImplementation(() => {});
  view();
  await screen.findByText(/Live updates disconnected/);
  expect(screen.getByRole("button", { name: "↻ Refresh" })).toBeTruthy();
  await screen.findByText(/1\/1 steps/, {}, { timeout: 4500 });
  expect(screen.queryByText(/Live updates disconnected/)).toBeNull();
  vi.restoreAllMocks();
});

it("recovers active run polling after a detail request fails", async () => {
  vi.useFakeTimers();
  let reads = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/events") ? new Response("") : ++reads === 2
    ? new Response(JSON.stringify({ detail: "Run temporarily unavailable" }), { status: 503 })
    : new Response(JSON.stringify({ id: "test", status: reads === 1 ? "queued" : "succeeded", steps: [] }))));
  view(); await act(async () => {});
  await act(async () => vi.advanceTimersByTimeAsync(3000));
  expect(screen.getByRole("button", { name: "Retry loading run" })).toBeTruthy();
  await act(async () => vi.advanceTimersByTimeAsync(3000));
  expect(screen.queryByRole("button", { name: "Retry loading run" })).toBeNull();
  expect(screen.getByText(/succeeded/)).toBeTruthy();
  await act(async () => vi.advanceTimersByTimeAsync(6000));
  expect(reads).toBe(3);
});

it("reports a cancellation race as already finished rather than falsely claiming cancellation", async () => {
  let finished = false;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (options?.method === "POST") { finished = true; return new Response(JSON.stringify({ cancelled: false })); }
    return url.endsWith("/events") ? new Response("") : new Response(JSON.stringify({ id: "test", status: finished ? "succeeded" : "running", steps: [] }));
  }));
  view(); fireEvent.click(await screen.findByRole("button", { name: "■ Cancel" }));
  await waitFor(() => expect(toast).toHaveBeenCalledWith("Run already finished", "info"));
});
