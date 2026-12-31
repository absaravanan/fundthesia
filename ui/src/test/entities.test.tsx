import { chooseSelect, openSelect } from "./select-helpers";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Entities, { EntityDetail } from "../pages/intel/Entities";

let replay: string | null = null;
vi.mock("../context", () => ({ useApp: () => ({ asOf: replay, readOnly: false, tokenValue: "alice", configuration: { navigation: [], settings: { views: [{ capability: "entities", label: "Credit facilities" }] } } }) }));
const types = [{ id: "credit_facility", name: "Credit facility", plural: "Credit facilities", fields: {
  outstanding_usd: { type: "number", title: "Outstanding USD", required: true }, secured: { type: "boolean", title: "Secured" },
} }];
const entity = { id: "credit_facility:acme", kind: "credit_facility", name: "Acme facility", status: "watch", fields: { outstanding_usd: 100, secured: false }, revision: "a".repeat(64), historical_metadata: true };
const metadata = { entity_types: types, configuration_revision: 7, permissions: { edit: true } };
afterEach(() => { cleanup(); vi.unstubAllGlobals(); replay = null; });

it("creates one shared typed entity and opens its detail after the save succeeds", async () => {
  let complete: (response: Response) => void = () => {};
  let saved = entity;
  const calls: { url: string; method: string; body: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    const body = options.body ? JSON.parse(String(options.body)) : null;
    calls.push({ url, method: options.method ?? "GET", body });
    if (options.method === "POST") {
      saved = { ...entity, ...body };
      return new Promise<Response>((resolve) => { complete = resolve; });
    }
    return new Response(JSON.stringify(url.includes("/entities?") ? { ...metadata, entities: [] } : { ...metadata, entity: saved }));
  }));
  render(<MemoryRouter initialEntries={["/intel/entities"]}><Routes><Route path="/intel/entities" element={<Entities />} /><Route path="/intel/entities/:entityId" element={<EntityDetail />} /></Routes></MemoryRouter>);
  await screen.findByRole("heading", { name: "Directory" });
  fireEvent.click(screen.getByRole("button", { name: "Add to directory" }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "New credit facility" } });
  fireEvent.change(screen.getByLabelText("Identifier"), { target: { value: "credit_facility:new" } });
  fireEvent.change(screen.getByLabelText(/Outstanding USD/), { target: { value: "2500" } });
  chooseSelect(screen.getByLabelText("Secured"), "false");
  fireEvent.click(screen.getByRole("button", { name: "Save shared entity" }));
  fireEvent.click(screen.getByRole("button", { name: "Save shared entity" }));
  expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ configuration_revision: 7, kind: "credit_facility", fields: { outstanding_usd: 2500, secured: false } });
  await act(async () => { complete(new Response(JSON.stringify({ ...metadata, entity: saved }))); });
  await screen.findByRole("heading", { name: "New credit facility" });
  expect(screen.getByText("2500")).toBeTruthy();
});

it("keeps unsaved edits after a conflict and makes replay entity detail read-only", async () => {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: string, options: RequestInit = {}) => {
    calls.push(options.method ?? "GET");
    return options.method === "PUT" ? new Response(JSON.stringify({ detail: "shared entity changed" }), { status: 409 })
      : new Response(JSON.stringify({ ...metadata, entity }));
  }));
  const view = render(<MemoryRouter initialEntries={["/intel/entities/credit_facility:acme"]}><Routes><Route path="/intel/entities/:entityId" element={<EntityDetail />} /></Routes></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Edit shared entity" }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Unsaved name" } });
  fireEvent.click(screen.getByRole("button", { name: "Save shared entity" }));
  await screen.findByRole("alert");
  expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("Unsaved name");
  expect((screen.getByRole("button", { name: "Save shared entity" }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByRole("button", { name: "Reload shared entity" })).toBeTruthy();
  view.unmount(); replay = "2026-01-01";
  render(<MemoryRouter initialEntries={["/intel/entities/credit_facility:acme"]}><Routes><Route path="/intel/entities/:entityId" element={<EntityDetail />} /></Routes></MemoryRouter>);
  await screen.findByRole("heading", { name: "Acme facility" });
  await waitFor(() => expect(screen.queryByRole("button", { name: "Edit shared entity" })).toBeNull());
  expect(calls.filter((method) => method !== "GET")).toEqual(["PUT"]);
});
