import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { EntityResearch } from "../components/intel/EntityResearch";
import { entityHref, researchPanels, type WorkspaceConfiguration } from "../workspace";
const config = {
  settings: { entity_types: [{ id: "company", name: "Company", plural: "Companies", node_kind: "organization", research: { sections: ["metrics"] } }] },
  navigation: [{ capability: "entities" }, { capability: "portfolio" }],
} as unknown as WorkspaceConfiguration;
vi.mock("../context", () => ({ useApp: () => ({ configuration: config, audience: "general", asOf: null, tokenValue: "alice" }) }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
it("uses one canonical record route for all configured types, independently of other enabled capabilities", () => {
  for (const kind of ["company", "organization", "person", "model", "issuer", "instrument", "thesis"]) {
    expect(entityHref(config, { id: `${kind}:acme`, kind, ticker: "ACME" })).toBe(`/intel/entities/${kind}%3Aacme`);
  }
  expect(entityHref({ ...config, navigation: [] }, { id: "person:analyst" })).toBeNull();
  expect(researchPanels(config, "company").sections).toEqual(["metrics"]);
  expect(researchPanels(config, "person").sections).toEqual([]);
});
it("loads research for a custom type and renders only explicitly enabled panels", async () => {
  const fetch = vi.fn(async (_url: string) => new Response(JSON.stringify({ sections: ["contributors"], insights: [], contributors: [{ person_id: "person:analyst", name: "Analyst" }], kpis: { revenue: [{ value: 10 }] } })));
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter><EntityResearch entityId="company:acme" /></MemoryRouter>);
  await screen.findByRole("heading", { name: "Recent developments" });
  expect(String(fetch.mock.calls[0]?.[0])).toContain("/intel/entities/company%3Aacme/research");
  expect(screen.getByRole("link", { name: "Analyst" }).getAttribute("href")).toBe("/intel/entities/person%3Aanalyst");
  expect(screen.queryByRole("heading", { name: "Key metrics" })).toBeNull();
  expect(screen.queryByRole("heading", { name: "Compute contracts" })).toBeNull();
});
it("does not infer specialized panels for a generic record", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ sections: [], insights: [] }))));
  render(<MemoryRouter><EntityResearch entityId="person:analyst" /></MemoryRouter>);
  await screen.findByText(/Coverage may be incomplete/);
  expect(screen.queryByRole("heading", { name: "Identities" })).toBeNull();
});
