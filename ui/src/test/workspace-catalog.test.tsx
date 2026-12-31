import { MemoryRouter } from "react-router";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import WorkspaceCatalog from "../pages/WorkspaceCatalog";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("requires exact checked content and explicit review before publishing shared research", async () => {
  const calls: { url: string; body: any }[] = [];
  let checked = false, published = false;
  const entry = { id: "draft-1", pack: "research", kind: "rules", key: "monitor", version: 2, status: "draft", body_hash: "exact-hash", body: { id: "monitor", table: { max_items: 12 } }, diff: "- max_items: 25\n+ max_items: 12" };
  vi.stubGlobal("fetch", vi.fn(async (input, init) => {
    const url = String(input), body = init?.body ? JSON.parse(String(init.body)) : null;
    calls.push({ url, body });
    if (url.endsWith("/checks")) { checked = true; return new Response(JSON.stringify({ results: [{ ok: true }] })); }
    if (url.endsWith("/publish")) { published = true; return new Response(JSON.stringify({ published: [entry] })); }
    if (url.endsWith("/objects/draft-1")) return new Response(JSON.stringify({ ...entry, status: published ? "active" : "draft", checks: checked ? { tested_body_hash: "exact-hash", workspace_revision: 3, dry_run: { ok: true } } : {} }));
    return new Response(JSON.stringify({ revision: 3, kinds: ["rules", "agent"], objects: [{ ...entry, status: published ? "active" : "draft" }] }));
  }));
  render(<MemoryRouter><WorkspaceCatalog workspaceId="credit" /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Load shared research configuration" }));
  fireEvent.click(await screen.findByRole("button", { name: "Open monitor version 2" }));
  await screen.findByRole("heading", { name: "Review monitor version 2" });
  expect(screen.getByRole("button", { name: "Activate research configuration" })).toHaveProperty("disabled", true);
  fireEvent.click(screen.getByRole("button", { name: "Run configuration checks" }));
  await screen.findByText("Checks finished. Review the results before publishing.");
  expect(screen.getByRole("button", { name: "Activate research configuration" })).toHaveProperty("disabled", true);
  fireEvent.click(screen.getByLabelText("I reviewed these changes and their check results"));
  fireEvent.click(screen.getByRole("button", { name: "Activate research configuration" }));
  await screen.findByText("Shared research configuration published for this workspace.");
  expect(calls.find((c) => c.url.endsWith("/publish"))?.body).toEqual({ expected_revision: 3, drafts: { "draft-1": "exact-hash" } });
  expect(calls.every((c) => c.url.startsWith("/api/workspaces/credit/catalog"))).toBe(true);
});

it("preserves edits and does not publish when a shared head changes", async () => {
  const original = { id: "active-1", pack: "research", kind: "rules", key: "monitor", version: 1, status: "active", body_hash: "h", body: { id: "monitor" } };
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input, init) => {
    const url = String(input); calls.push(url);
    if (init?.method === "POST") return new Response(JSON.stringify({ detail: "active configuration changed; reload before creating a new draft" }), { status: 409 });
    return new Response(JSON.stringify(url.includes("/objects/") ? original : { revision: 1, kinds: ["rules"], objects: [original] }));
  }));
  render(<MemoryRouter><WorkspaceCatalog workspaceId="credit" /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Load shared research configuration" }));
  fireEvent.click(await screen.findByRole("button", { name: "Open monitor version 1" }));
  const editor = await screen.findByLabelText("Configuration content");
  await screen.findByRole("heading", { name: "Review monitor version 1" });
  fireEvent.change(editor, { target: { value: '{"id":"my-unsaved-research"}' } });
  fireEvent.click(screen.getByRole("button", { name: "Save as new configuration draft" }));
  await screen.findByRole("alert");
  expect((editor as HTMLTextAreaElement).value).toContain("my-unsaved-research");
  expect(calls.some((url) => url.endsWith("/publish"))).toBe(false);
});
