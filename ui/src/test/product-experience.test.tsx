import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { productViewName } from "../product";
import { researchPanels, type WorkspaceConfiguration } from "../workspace";
import { InsightCard } from "../components/intel/InsightCard";
import { NothingMaterial } from "../components/intel/NothingMaterial";
import { ConfigurationEditor } from "../components/admin/ConfigurationEditor";
import { ConsoleSections } from "../layout/ConsoleSections";
vi.mock("../context", () => ({ useApp: () => ({ audience: "general", me: { permissions: ["console:view_agents", "console:view_tools"] } }) }));
afterEach(cleanup);
it("keeps product sections fixed even when saved workspace labels differ", () => {
  for (const saved of ["AI labs", "Companies", "Stocks"]) {
    expect(productViewName("entities", saved)).toBe("Directory");
    expect(productViewName("portfolio", saved)).toBe("Portfolio");
  }
  const config = { settings: { entity_types: [{ id: "company", plural: "Companies" }] } } as unknown as WorkspaceConfiguration;
  expect(researchPanels(config, "company").sections).toEqual([]);
});
it("shows relevance, evidence and sample provenance while keeping analysis expandable", () => {
  const view = render(<MemoryRouter><InsightCard card={{ id: "smp_one", claim: "A new finding", tier: "high", sources: 2, take: { summary: "It affects an important research question", suggested_step: "Check the filing" }, why: { row: "m1" } }} /></MemoryRouter>);
  expect(screen.getByText("Sample data")).toBeTruthy();
  expect(screen.getByRole("link", { name: "2 sources · View evidence" }).getAttribute("href")).toBe("/intel/insight/smp_one#evidence");
  expect(screen.getByText("It affects an important research question")).toBeTruthy();
  expect(view.container.querySelector("details")?.open).toBe(false);
  expect(screen.getByRole("button", { name: "Investigate further" })).toBeTruthy();
});
it("does not claim complete coverage when collection is incomplete", () => {
  render(<MemoryRouter><NothingMaterial nm={{ reviewed: 20, filtered: 4 }} coverageIncomplete /></MemoryRouter>);
  expect(screen.getByRole("status").textContent).toContain("Coverage is incomplete");
  expect(screen.getByRole("status").textContent).not.toContain("Nothing material");
});
it("preserves advanced settings when editing a common agent field", () => {
  const change = vi.fn();
  render(<MemoryRouter><ConfigurationEditor kind="agent" value={JSON.stringify({ text: "Analyze", front: { model_role: "writer", budget_usd: .2, interrupt_on: { publish: true }, tools: [] } })} onChange={change} readOnly={false} /></MemoryRouter>);
  fireEvent.change(screen.getByLabelText("Spending limit per run (USD)"), { target: { value: "0.5" } });
  expect(JSON.parse(change.mock.calls[0][0])).toMatchObject({ text: "Analyze", front: { budget_usd: .5, interrupt_on: { publish: true } } });
});
it("keeps related console destinations together without exposing unavailable tabs", () => {
  render(<MemoryRouter initialEntries={["/admin/tools"]}><ConsoleSections /></MemoryRouter>);
  expect(screen.getByRole("link", { name: "Tools" }).getAttribute("aria-current")).toBe("page");
  expect(screen.getByRole("link", { name: "Agents" })).toBeTruthy();
  expect(screen.queryByRole("link", { name: "Instructions" })).toBeNull();
});
