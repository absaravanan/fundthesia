import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { ResearchLens } from "../layout/ResearchLens";
import type { WorkspaceConfiguration } from "../workspace";

const select = vi.fn();
const definitions = [
  { id: "investment", name: "Investment", description: "Holdings and exposure" },
  { id: "engineering", name: "Engineering", description: "Adoption and trials" },
  { id: "restricted", name: "Restricted", description: "Private team" },
];
let configuration = { settings: { audiences: definitions }, me: { audiences: ["investment", "engineering"] }, permissions: { manage_settings: true } } as unknown as WorkspaceConfiguration;
vi.mock("../context", () => ({ useApp: () => ({ audience: "investment", setAudience: select, configuration }) }));
afterEach(() => { cleanup(); select.mockClear(); configuration = { ...configuration, settings: { ...configuration.settings, audiences: definitions }, me: { ...configuration.me, audiences: ["investment", "engineering"] }, permissions: { ...configuration.permissions, manage_settings: true } }; });

it("shows configured names and descriptions, restricts access and restores focus after selection", () => {
  render(<MemoryRouter><ResearchLens /></MemoryRouter>);
  const trigger = screen.getByRole("button", { name: "Research focus: Investment" });
  fireEvent.click(trigger);
  expect(screen.getByRole("menuitemradio", { name: "Investment" }).getAttribute("aria-checked")).toBe("true");
  expect(screen.getByText("Adoption and trials")).toBeTruthy();
  expect(screen.queryByRole("menuitemradio", { name: "Restricted" })).toBeNull();
  expect(screen.getByRole("menuitem", { name: "Manage research focuses" }).getAttribute("href")).toBe("/workspace/settings");
  fireEvent.click(screen.getByRole("menuitemradio", { name: "Engineering" }));
  expect(select).toHaveBeenCalledWith("engineering");
  expect(screen.queryByRole("menu")).toBeNull();
  expect(document.activeElement).toBe(trigger);
});

it("shows a static name for one permitted lens", () => {
  configuration.me.audiences = ["investment"];
  render(<MemoryRouter><ResearchLens /></MemoryRouter>);
  expect(screen.getByText("Investment")).toBeTruthy();
  expect(screen.queryByRole("button")).toBeNull();
});

it("searches long lists, supports arrow navigation and hides admin controls for readers", () => {
  const audiences = Array.from({ length: 20 }, (_, index) => ({ id: `team_${index}`, name: `Team ${index}`, description: `Purpose ${index}` }));
  configuration = { ...configuration, settings: { ...configuration.settings, audiences }, me: { ...configuration.me, audiences: audiences.map((a) => a.id) }, permissions: { ...configuration.permissions, manage_settings: false } };
  render(<MemoryRouter><ResearchLens /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Research focus: Choose a focus" }));
  fireEvent.change(screen.getByRole("searchbox", { name: "Search research focuses" }), { target: { value: "Purpose 19" } });
  expect(screen.getAllByRole("menuitemradio")).toHaveLength(1);
  fireEvent.keyDown(screen.getByRole("searchbox"), { key: "ArrowDown" });
  expect(document.activeElement).toBe(screen.getByRole("menuitemradio", { name: "Team 19" }));
  expect(screen.queryByRole("menuitem", { name: "Manage research focuses" })).toBeNull();
});
