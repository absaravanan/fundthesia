import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Filtered from "../pages/system/Filtered";
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
it("links to the insight ID and records a rescue once while the request is pending", async () => {
  let done!: (value: Response) => void;
  const fetch = vi.fn(async (_url: string, options?: RequestInit) => options?.method === "POST" ? new Promise<Response>((resolve) => { done = resolve; }) : new Response(JSON.stringify([{ id: "sup", unit: "insight:ins_filtered", step: "gate" }])));
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter><Filtered /></MemoryRouter>);
  expect((await screen.findByRole("link", { name: "insight:ins_filtered" })).getAttribute("href")).toBe("/intel/insight/ins_filtered");
  const rescue = screen.getByRole("button", { name: /^Flag for review$/ });
  fireEvent.click(rescue); fireEvent.click(rescue);
  expect(fetch.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
  expect((screen.getByRole("button", { name: "Recording…" }) as HTMLButtonElement).disabled).toBe(true);
  await act(async () => { done(new Response(JSON.stringify({ rescued: "sup" }))); });
});
