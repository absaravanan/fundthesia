import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { Shell } from "../layout/Shell";

vi.mock("../context", () => ({ useApp: () => ({ audience: "investment", tokenValue: "demo", me: { user_id: "demo" }, theme: "dark", themeMode: "dark", setThemeMode: vi.fn(), toast: vi.fn() }) }));
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
function setup() {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("[]")));
  return render(<MemoryRouter initialEntries={["/intel/reports"]}><Shell><h1>Report content</h1></Shell></MemoryRouter>);
}
it("closes mobile navigation when the current page is selected", () => {
  const { container } = setup();
  fireEvent.click(screen.getByRole("button", { name: "Open navigation" }));
  expect(container.querySelector(".shell-content")?.hasAttribute("inert")).toBe(true);
  fireEvent.click(screen.getByRole("link", { name: "Reports" }));
  expect(container.querySelector(".shell-content")?.hasAttribute("inert")).toBe(false);
});
it("restores main-content interaction when an open mobile drawer becomes desktop navigation", () => {
  const listeners = new Set<() => void>();
  const media = { matches: false, addEventListener: (_event: string, fn: () => void) => listeners.add(fn), removeEventListener: (_event: string, fn: () => void) => listeners.delete(fn) };
  vi.stubGlobal("matchMedia", vi.fn(() => media));
  const { container } = setup();
  fireEvent.click(screen.getByRole("button", { name: "Open navigation" }));
  expect(container.querySelector(".shell-content")?.hasAttribute("inert")).toBe(true);
  act(() => { media.matches = true; listeners.forEach((fn) => fn()); });
  expect(container.querySelector(".shell-content")?.hasAttribute("inert")).toBe(false);
});
it("closes the mobile drawer before opening workspace search", async () => {
  vi.spyOn(HTMLElement.prototype, "getClientRects").mockReturnValue({ length: 1 } as DOMRectList);
  const { container } = setup();
  fireEvent.click(screen.getByRole("button", { name: "Open navigation" }));
  fireEvent.click(screen.getByRole("button", { name: "Search workspace" }));
  await screen.findByRole("dialog", { name: "Search" });
  expect(container.querySelector(".shell-content")?.hasAttribute("inert")).toBe(false);
  expect(document.activeElement).toBe(screen.getByRole("combobox", { name: "Search" }));
});
