import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { useDeepDive } from "../components/intel/FeedbackBar";

function Launcher() { const { run, card } = useDeepDive(); return <><button onClick={() => run({ insight_id: "insight" })}>Deep dive</button>{card}</>; }
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
it("requires approval, cancels without launching, prevents duplicate approval and links the queued task", async () => {
  let finish: (response: Response) => void = () => {};
  const fetch = vi.fn(async (_url: string, options: RequestInit) => {
    const body = JSON.parse(String(options.body));
    if (!body.approval_token) return new Response(JSON.stringify({ detail: { needs_approval: true, tool: "action_request_deep_dive", args: { insight_id: "insight" }, est_usd: 1, approval_token: "private-approval" } }), { status: 409 });
    return new Promise<Response>((resolve) => { finish = resolve; });
  });
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter><Launcher /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Deep dive" }));
  await screen.findByRole("alertdialog");
  expect(screen.queryByText("private-approval")).toBeNull();
  expect(screen.getByText("Estimated cost")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(fetch).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "Deep dive" }));
  await screen.findByRole("alertdialog");
  const approve = screen.getByRole("button", { name: "Approve and run" });
  fireEvent.click(approve); fireEvent.click(approve);
  expect(fetch).toHaveBeenCalledTimes(3);
  await act(async () => { finish(new Response(JSON.stringify({ task_id: "bg-research" }))); });
  expect(screen.getByRole("link", { name: "View research task →" }).getAttribute("href")).toBe("/intel/tasks/bg-research");
  expect(screen.getByText(/Investigation queued/)).toBeTruthy();
});
