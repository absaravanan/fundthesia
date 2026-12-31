import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { InsightCard } from "../components/intel/InsightCard";
import { audienceInfo, type WorkspaceConfiguration } from "../workspace";

let presentation = "generic";
const configuration = () => ({ settings: { audiences: [{ id: "committee", name: "Credit committee", presentation }] } }) as WorkspaceConfiguration;
vi.mock("../context", () => ({ useApp: () => ({ configuration: configuration(), audience: "committee" }) }));
afterEach(() => { cleanup(); presentation = "generic"; });

it.each([["generic", "generic"], ["investment", "pm"], ["technical", "ai"]])("uses %s presentation for an arbitrary audience identifier", (mode, variant) => {
  presentation = mode;
  render(<MemoryRouter><InsightCard actions={false} card={{ id: "covenant", claim: "A covenant was amended", tier: "high", take: { summary: "Review credit headroom", adopt: "trial", how_to_try: "Measure covenant coverage" } }} /></MemoryRouter>);
  expect(screen.getByTestId("insight-card").getAttribute("data-variant")).toBe(variant);
  expect(audienceInfo(configuration(), "committee").name).toBe("Credit committee");
  if (mode === "generic") expect(screen.getByText("Review credit headroom")).toBeTruthy();
  if (mode === "technical") expect(screen.getByTestId("verdict").textContent).toBe("TRIAL");
});
