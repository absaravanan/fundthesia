import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Register from "../pages/system/Register";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
it("reviews a candidate in-page, cancels without mutation, then submits its rationale once", async () => {
  let open = true, finish: (response: Response) => void = () => {};
  const fetch = vi.fn(async (url: string, options?: RequestInit) => {
    if (options?.method === "POST") return new Promise<Response>((resolve) => { finish = resolve; });
    return new Response(JSON.stringify(url.includes("/candidates") ? open ? [{ id: "candidate", name: "Review Lab", kind: "lab", sources: ["research"] }] : [] : {}));
  });
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter><Register /></MemoryRouter>);
  fireEvent.click(screen.getByRole("tab", { name: "Candidate inbox" }));
  fireEvent.click(await screen.findByRole("button", { name: "Promote" }));
  const dialog = screen.getByRole("dialog", { name: "Promote Review Lab" });
  fireEvent.change(within(dialog).getByRole("textbox", { name: "Rationale (optional)" }), { target: { value: "Reviewed the evidence" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(fetch.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(0);
  expect(screen.getByText("Review Lab")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Promote" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Rationale (optional)" }), { target: { value: "Reviewed again" } });
  const confirm = screen.getByRole("button", { name: "Promote candidate" });
  fireEvent.click(confirm); fireEvent.click(confirm);
  const posts = fetch.mock.calls.filter(([, options]) => options?.method === "POST");
  expect(posts).toHaveLength(1);
  expect(JSON.parse(String(posts[0][1]?.body))).toMatchObject({ status: "promoted", rationale: "Reviewed again" });
  await act(async () => { open = false; finish(new Response(JSON.stringify({ status: "promoted" }))); });
  await screen.findByText("No proposed additions await review.");
});
it("offers revert only for supported changes and keeps failures visible in the review dialog", async () => {
  vi.stubGlobal("fetch", vi.fn(async (_url: string, options?: RequestInit) => options?.method === "POST"
    ? new Response(JSON.stringify({ detail: "A later change depends on this one" }), { status: 409 })
    : new Response(JSON.stringify([{ seq: 1, action: "add_entity", outcome: "applied", revertible: true }, { seq: 2, action: "candidate_promoted", outcome: "applied", revertible: false }]))));
  render(<MemoryRouter initialEntries={["/?tab=changelog"]}><Register /></MemoryRouter>);
  const button = await screen.findByRole("button", { name: /Revert/ });
  expect(screen.getAllByRole("button", { name: /Revert/ })).toHaveLength(1);
  fireEvent.click(button);
  fireEvent.change(screen.getByRole("textbox", { name: "Reason" }), { target: { value: "Correct this record" } });
  fireEvent.click(screen.getByRole("button", { name: "Revert change" }));
  await screen.findByText("A later change depends on this one");
  expect(screen.getByRole("dialog")).toBeTruthy();
  await waitFor(() => expect((screen.getByRole("button", { name: "Revert change" }) as HTMLButtonElement).disabled).toBe(false));
});
