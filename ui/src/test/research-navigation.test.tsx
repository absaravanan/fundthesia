import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { AccountMenu } from "../layout/WorkspaceControls";
import { RunLink } from "../components/RunLink";
import { isResearchLocation, researchDestination, researchLanding, researchSection } from "../navigation";
import type { WorkspaceConfiguration } from "../workspace";
const { setThemeMode } = vi.hoisted(() => ({ setThemeMode: vi.fn() }));
vi.mock("../context", () => ({ useApp: () => ({ me: { user_id: "Analyst", role: "analyst" }, themeMode: "system", setThemeMode }) }));
afterEach(() => { cleanup(); vi.clearAllMocks(); });
it("keeps saved task, trace and filtered links in research and labels console destinations separately", () => {
  expect(researchDestination("/admin/tasks/task-1?status=running")).toBe("/intel/tasks/task-1?status=running");
  expect(researchDestination("/system/runs/run-1")).toBe("/intel/runs/run-1");
  expect(researchDestination("/intel/system/filtered?step=gate")).toBe("/intel/filtered?step=gate");
  expect(researchDestination("/system/ops")).toBe("/admin/ops");
  expect(researchDestination("/admin/quality")).toBe("/admin/evals");
  expect(researchSection("/intel/runs/run-1")).toBe("/intel/tasks");
});
it("does not choose an administrative capability as the research landing page", () => {
  const configuration = { settings: { landing_capability: "quality" }, navigation: [{ capability: "quality", path: "/admin/evals" }, { capability: "feed", path: "/intel" }] } as WorkspaceConfiguration;
  expect(researchLanding(configuration)).toBe("/intel");
  expect(isResearchLocation("//example.com/intel")).toBe(false);
  expect(isResearchLocation("/intel\\evil")).toBe(false);
  expect(isResearchLocation("/intel/book?fund=one&sort=weight")).toBe(true);
});
it("offers appearance in the account menu with a selected state and no native picker", () => {
  render(<MemoryRouter><AccountMenu /></MemoryRouter>);
  expect(screen.queryByRole("menuitemradio")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Account menu" }));
  expect(screen.getByRole("menuitemradio", { name: "System" }).getAttribute("aria-checked")).toBe("true");
  fireEvent.click(screen.getByRole("menuitemradio", { name: "Dark" }));
  expect(setThemeMode).toHaveBeenCalledWith("dark");
  expect(document.querySelector("select")).toBeNull();
});
it.each([["/intel/reports/report-1", "/intel/runs/run-1"], ["/admin/tasks/task-1", "/admin/runs/run-1"]])("opens traces in the same navigation context from %s", (from, destination) => {
  render(<MemoryRouter initialEntries={[from]}><RunLink id="run-1" /></MemoryRouter>);
  expect(screen.getByRole("link").getAttribute("href")).toBe(destination);
});
