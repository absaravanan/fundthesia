import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { EntityPicker } from "../components/intel/EntityPicker";
import { WorkspaceSwitcher } from "../layout/WorkspaceSwitcher";

vi.mock("../context", () => ({ useApp: () => ({
  configuration: { workspace: { id: "frontier", name: "Frontier Labs", status: "active" }, me: { role: "analyst", read_only: false } },
  workspaces: [{ id: "frontier", name: "Frontier Labs", status: "active" }, { id: "credit", name: "Credit research", status: "active" }, { id: "old", name: "Old workspace", status: "archived" }],
}) }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

it("shows the current workspace, excludes archived choices, and keeps Escape inside the menu", async () => {
  const parentKey = vi.fn();
  vi.spyOn(HTMLElement.prototype, "getClientRects").mockReturnValue({ length: 1 } as DOMRectList);
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => window.setTimeout(() => callback(0), 0));
  render(<div onKeyDown={parentKey}><WorkspaceSwitcher /></div>);
  const trigger = screen.getByRole("button", { name: "Switch workspace" });
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
  const current = screen.getByRole("menuitemradio", { name: "Frontier Labs" });
  await waitFor(() => expect(document.activeElement).toBe(current));
  expect(current.getAttribute("aria-checked")).toBe("true");
  expect(screen.getByRole("menuitemradio", { name: "Credit research" }).getAttribute("href")).toBe("/w/credit/intel");
  expect(screen.queryByRole("menuitemradio", { name: "Old workspace" })).toBeNull();
  fireEvent.keyDown(current, { key: "ArrowDown" });
  expect(document.activeElement).toBe(screen.getByRole("menuitemradio", { name: "Credit research" }));
  parentKey.mockClear();
  fireEvent.keyDown(document.activeElement!, { key: "Escape" });
  expect(screen.queryByRole("menu")).toBeNull();
  expect(document.activeElement).toBe(trigger);
  expect(parentKey).not.toHaveBeenCalled();
});

it("filters entities without losing selections and removes selected chips explicitly", () => {
  const change = vi.fn();
  const options = [{ id: "a", name: "Anthropic" }, { id: "o", name: "OpenAI" }];
  render(<EntityPicker options={options} value={["o"]} onChange={change} />);
  fireEvent.click(screen.getByText("Select related entities"));
  fireEvent.change(screen.getByRole("textbox", { name: "Search related entities" }), { target: { value: "anth" } });
  expect(screen.queryByRole("checkbox", { name: "OpenAI" })).toBeNull();
  fireEvent.click(screen.getByRole("checkbox", { name: "Anthropic" }));
  expect(change).toHaveBeenLastCalledWith(["o", "a"]);
  fireEvent.click(screen.getByRole("button", { name: "Remove OpenAI" }));
  expect(change).toHaveBeenLastCalledWith([]);
});
