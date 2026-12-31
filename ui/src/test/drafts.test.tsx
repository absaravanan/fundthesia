import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Drafts from "../pages/intel/Drafts";
vi.mock("../context", () => ({ useApp: () => ({ tokenValue: "admin", me: { role: "admin" }, isOperator: true, readOnly: false }) }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
it("does not show a late private-draft response in the review inbox", async () => {
  let finish!: (value: Response) => void;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("review=true") ? new Response(JSON.stringify([{ id: "review", claim: "Selected submission", status: "submitted", owner_id: "other" }])) : new Promise<Response>((resolve) => { finish = resolve; })));
  render(<MemoryRouter><Drafts /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Review submissions" }));
  await screen.findByText("Selected submission");
  await act(async () => { finish(new Response(JSON.stringify([{ id: "private", claim: "Private draft arriving late", status: "draft", owner_id: "admin" }]))); });
  expect(screen.queryByText("Private draft arriving late")).toBeNull();
  expect(screen.getByRole("heading", { name: "Insight reviews" })).toBeTruthy();
});
