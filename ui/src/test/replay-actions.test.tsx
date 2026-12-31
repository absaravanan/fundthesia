import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { api, setApiAsOf } from "../api";
import { FeedbackBar } from "../components/intel/FeedbackBar";
import { requestDeepDive } from "../components/intel/actions";

const state = vi.hoisted(() => ({ asOf: null as string | null, readOnly: false, toast: vi.fn() }));
vi.mock("../context", () => ({ useApp: () => state }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); setApiAsOf(null); state.asOf = null; state.readOnly = false; });

it("disables historical insight actions and restores them when returning live", () => {
  state.asOf = "2026-11-02T00:00:00Z";
  const view = render(<MemoryRouter><FeedbackBar insightId="historical" audience="investment" /></MemoryRouter>);
  for (const name of ["Useful", "Monitor updates", "Investigate further"]) expect((screen.getByRole("button", { name }) as HTMLButtonElement).disabled).toBe(true);
  state.asOf = null;
  view.rerender(<MemoryRouter><FeedbackBar insightId="historical" audience="investment" /></MemoryRouter>);
  for (const name of ["Useful", "Monitor updates", "Investigate further"]) expect((screen.getByRole("button", { name }) as HTMLButtonElement).disabled).toBe(false);
});

it("blocks research mutations before fetch during replay while permitting historical reads and sign-out", async () => {
  const fetch = vi.fn(async (_url: string) => new Response(JSON.stringify({ ok: true })));
  vi.stubGlobal("fetch", fetch);
  setApiAsOf("2026-11-02T00:00:00Z");
  for (const write of [() => api.post("/intel/watch", {}), () => api.patch("/intel/watch/one", {}), () => api.put("/intel/drafts/one", {}), () => api.delete("/intel/watch/one")]) {
    await expect(write()).rejects.toThrow("Replay mode is read-only");
  }
  expect(fetch).not.toHaveBeenCalled();
  await api.get("/intel/insights/historical");
  expect(String(fetch.mock.calls[0]?.[0])).toContain("as_of=2026-11-02");
  await api.post("/auth/logout");
  setApiAsOf(null);
  await api.patch("/intel/watch/one", {});
  expect(fetch).toHaveBeenCalledTimes(3);
});

it("discards a pending deep-dive approval when entering replay", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: { needs_approval: true, tool: "action_request_deep_dive", approval_token: "approval" } }), { status: 409 })));
  const view = render(<MemoryRouter><FeedbackBar insightId="historical" audience="investment" /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Investigate further" }));
  await screen.findByRole("alertdialog");
  state.asOf = "2026-11-02T00:00:00Z";
  view.rerender(<MemoryRouter><FeedbackBar insightId="historical" audience="investment" /></MemoryRouter>);
  expect(screen.queryByRole("alertdialog")).toBeNull();
  state.asOf = null;
  view.rerender(<MemoryRouter><FeedbackBar insightId="historical" audience="investment" /></MemoryRouter>);
  expect(screen.queryByRole("alertdialog")).toBeNull();
});

it("does not turn an ordinary conflict into a deep-dive approval dialog", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "Research has changed" }), { status: 409 })));
  await expect(requestDeepDive({ insight_id: "changed" })).rejects.toThrow("Research has changed");
});

it("does not restore an approval response that arrives after entering replay", async () => {
  let finish: (response: Response) => void = () => {};
  vi.stubGlobal("fetch", vi.fn(async () => new Promise<Response>((resolve) => { finish = resolve; })));
  const view = render(<MemoryRouter><FeedbackBar insightId="historical" audience="investment" /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Investigate further" }));
  state.asOf = "2026-11-02T00:00:00Z";
  view.rerender(<MemoryRouter><FeedbackBar insightId="historical" audience="investment" /></MemoryRouter>);
  const { act } = await import("@testing-library/react");
  await act(async () => finish(new Response(JSON.stringify({ detail: { needs_approval: true, approval_token: "late" } }), { status: 409 })));
  state.asOf = null;
  view.rerender(<MemoryRouter><FeedbackBar insightId="historical" audience="investment" /></MemoryRouter>);
  expect(screen.queryByRole("alertdialog")).toBeNull();
});
