import { chooseSelect, openSelect } from "./select-helpers";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Runs from "../pages/system/Runs";
import Run from "../pages/system/Run";
import Tasks from "../pages/system/Tasks";

vi.mock("../context", () => ({ useApp: () => ({ tokenValue: "test", readOnly: false, isOperator: true, toast: vi.fn() }) }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); });
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
function Location() { const location = useLocation(); return <output aria-label="Current route">{location.pathname+location.search}</output>; }

it("pages through older runs and retains the history context through detail navigation", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const query = new URL(url, "http://localhost").searchParams;
    if (url.endsWith("/presets")) return json(["test/shared@1", "test/older@1"]);
    if (url.endsWith("/older")) return json({ id: "older", status: "succeeded", steps: [] });
    return json(query.get("offset") === "50" || query.get("preset") === "test/older@1" ? [{ id: "older", preset: "test/older@1", status: "succeeded" }]
      : Array.from({ length: 51 }, (_, i) => ({ id: `recent-${i}`, preset: "test/shared@1", status: "succeeded" })));
  }));
  render(<MemoryRouter initialEntries={["/admin/runs?keep=yes"]}><Location /><Routes><Route path="/admin/runs" element={<Runs />} /><Route path="/admin/runs/:id" element={<Run />} /></Routes></MemoryRouter>);
  await screen.findByRole("link", { name: "recent-0" });
  expect(screen.queryByRole("link", { name: "recent-50" })).toBeNull();
  openSelect(screen.getByLabelText("Preset"));
  expect(screen.getByRole("option", { name: "test/older@1" })).toBeTruthy();
  fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  fireEvent.click(await screen.findByRole("link", { name: "older" }));
  fireEvent.click(await screen.findByRole("link", { name: "← Runs" }));
  await screen.findByRole("link", { name: "older" });
  expect(screen.getByLabelText("Current route").textContent).toContain("offset=50");
  expect(screen.getByLabelText("Current route").textContent).toContain("keep=yes");
  chooseSelect(screen.getByLabelText("Preset"), "test/older@1");
  await screen.findByRole("link", { name: "older" });
  expect(screen.getByLabelText("Current route").textContent).not.toContain("offset");
});

it("polls queued run history and stops once the run completes", async () => {
  vi.useFakeTimers();
  let reads = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/presets") ? json([]) : json([{ id: "queued-run", status: ++reads === 1 ? "queued" : "succeeded" }])));
  render(<MemoryRouter><Runs /></MemoryRouter>);
  await act(async () => {});
  await act(async () => vi.advanceTimersByTimeAsync(10000));
  expect(screen.getByText(/succeeded/)).toBeTruthy();
  await act(async () => vi.advanceTimersByTimeAsync(20000));
  expect(reads).toBe(2);
});

it("keeps run rows visible when preset metadata fails and retries the choices", async () => {
  let tries = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/presets") ? ++tries === 1 ? json({ detail: "Unavailable" }, 503) : json(["test/older@1"])
    : json([{ id: "visible-run", status: "succeeded", preset: "test/shared@1" }])));
  render(<MemoryRouter><Runs /></MemoryRouter>);
  await screen.findByRole("link", { name: "visible-run" });
  fireEvent.click(await screen.findByRole("button", { name: "Retry preset choices" }));
  await act(async () => {});
  openSelect(screen.getByLabelText("Preset"));
  await screen.findByRole("option", { name: "test/older@1" });
  expect(screen.queryByRole("alert")).toBeNull();
});

it("opens an older task and keeps its history page when closing the detail", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("/system/tasks/older") ? json({ id: "older", status: "succeeded", result: { answer: "Older task output" } })
    : json(url.includes("offset=50") ? [{ id: "older", status: "succeeded" }] : Array.from({ length: 51 }, (_, i) => ({ id: `task-${i}`, status: "succeeded" })))));
  render(<MemoryRouter initialEntries={["/system/tasks?keep=yes"]}><Location /><Routes><Route path="/system/tasks" element={<Tasks />} /><Route path="/system/tasks/:id" element={<Tasks />} /><Route path="/admin/tasks" element={<Tasks />} /></Routes></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Next" }));
  fireEvent.click(await screen.findByRole("link", { name: "older" }));
  await screen.findByText("Older task output");
  fireEvent.click(screen.getByRole("link", { name: "close" }));
  expect(screen.getByLabelText("Current route").textContent).toContain("offset=50");
  expect(screen.getByLabelText("Current route").textContent).toContain("keep=yes");
});
