import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useApi } from "../hooks";
import { recoverPreload } from "../recovery";

function Resource({ path }: { path: string | null }) { const { data, error } = useApi<{ name: string }>(path); return <div>{error ?? data?.name ?? "Loading"}</div>; }
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
it("hides the previous fund immediately and does not restore it when the next request fails", async () => {
  let rejectNext: (value: Response) => void = () => {};
  vi.stubGlobal("fetch", vi.fn((url: string) => url.includes("fund-a") ? Promise.resolve(new Response(JSON.stringify({ name: "Fund A holdings" }))) : new Promise<Response>((resolve) => { rejectNext = resolve; })));
  const view = render(<Resource path="/intel/book?fund=fund-a" />);
  await screen.findByText("Fund A holdings");
  view.rerender(<Resource path="/intel/book?fund=fund-b" />);
  expect(screen.queryByText("Fund A holdings")).toBeNull();
  await act(async () => { rejectNext(new Response(JSON.stringify({ detail: "Not found" }), { status: 404 })); });
  await waitFor(() => expect(screen.getByText(/Not found/)).toBeTruthy());
  view.rerender(<Resource path={null} />);
  expect(screen.queryByText(/Not found/)).toBeNull();
});
it("recovers a replaced lazy bundle once, with a loop guard", () => {
  const data = new Map<string, string>(); const storage = { getItem: (key: string) => data.get(key) ?? null, setItem: (key: string, value: string) => { data.set(key, value); } };
  const reload = vi.fn(); const first = new Event("vite:preloadError", { cancelable: true });
  recoverPreload(first, storage, "build-a", reload);
  expect(first.defaultPrevented).toBe(true); expect(reload).toHaveBeenCalledTimes(1);
  recoverPreload(new Event("vite:preloadError"), storage, "build-a", reload);
  expect(reload).toHaveBeenCalledTimes(1);
});
