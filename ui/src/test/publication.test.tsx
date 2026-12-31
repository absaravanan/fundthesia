import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { PublishInsight, type InsightDraft } from "../components/intel/PublishInsight";

const quote = "The company announced a new research product.";
const draft: InsightDraft = { id: "draft-1", version: 1, status: "draft", claim: quote, summary: "", insight_type: "research", entities: [], evidence_ids: ["ev-private"],
  is_owner: true, owner_id: "alice", evidence: [], allow_evidence_sharing: false };
const verified = { ...draft, version: 2, verification: { ok: true, method: "source_quotes", issues: [] },
  evidence: [{ value: quote, source_title: "Company announcement", requires_sharing: true }] };

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("distinguishes identical quote text by source and saves only the chosen reference", async () => {
  const choices = ["a", "b"].map((key) => ({ id: `ev-${key}`, quote, source_title: "Same announcement title",
    source_url: `https://example.test/source-${key}`, requires_sharing: true }));
  const savedBodies: any[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (options?.method === "POST" && url.endsWith("/intel/drafts")) {
      const body = JSON.parse(String(options.body)); savedBodies.push(body);
      return new Response(JSON.stringify({ ...draft, evidence_ids: body.evidence_ids,
        evidence: [{ value: quote, ...choices[1] }] }));
    }
    return new Response(JSON.stringify(url.includes("/configuration/options") ? { insight_types: [{ id: "research", name: "Research" }], entities: [] }
      : url.includes("/configuration") ? { settings: { publication: { review_required: true } } } : choices));
  }));
  render(<MemoryRouter><PublishInsight initialClaim={quote} onClose={() => {}} /></MemoryRouter>);
  const first = await screen.findByRole("checkbox", { name: `Select quote: ${quote} · https://example.test/source-a · ev-a` });
  const second = screen.getByRole("checkbox", { name: `Select quote: ${quote} · https://example.test/source-b · ev-b` });
  expect(screen.getByRole("link", { name: "https://example.test/source-a" }).getAttribute("href")).toBe("https://example.test/source-a");
  fireEvent.click(second);
  expect((first as HTMLInputElement).checked).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Save private draft" }));
  await screen.findByText("Private draft saved.");
  expect(savedBodies[0].evidence_ids).toEqual(["ev-b"]);
});

it("shows the selected source URL and reference during review without enabling evidence edits", () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ settings: { publication: { review_required: true } } }))));
  render(<MemoryRouter><PublishInsight draft={{ ...verified, evidence_ids: undefined, status: "submitted", is_owner: false,
    evidence: [{ value: quote, source_item_id: "selected-source", source_title: "Selected announcement", source_url: "https://example.test/selected", requires_sharing: true }] }} onClose={() => {}} /></MemoryRouter>);
  expect(screen.getByRole("link", { name: "https://example.test/selected" }).getAttribute("href")).toBe("https://example.test/selected");
  expect(screen.getByText("selected-source")).toBeTruthy();
  expect(screen.queryByText("ev-private")).toBeNull();
  expect(screen.queryByRole("checkbox", { name: /Select quote:/ })).toBeNull();
});

it("keeps unsupported source URL schemes as text rather than an actionable link", () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ settings: { publication: { review_required: true } } }))));
  render(<MemoryRouter><PublishInsight draft={{ ...verified, status: "submitted", is_owner: false,
    evidence: [{ value: quote, source_url: "javascript:alert(1)", requires_sharing: true }] }} onClose={() => {}} /></MemoryRouter>);
  expect(screen.getByText("javascript:alert(1)")).toBeTruthy();
  expect(screen.queryByRole("link", { name: "javascript:alert(1)" })).toBeNull();
});

it("reloads stale shared matches without losing the saved claim or selected quote", async () => {
  const matched = { ...verified, matching_insights: [{ id: "shared-old", revision: 1, claim: quote }] };
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (url.endsWith("/publish")) return new Response(JSON.stringify({ detail: "matching shared insight changed; reload its current revision" }), { status: 409 });
    return new Response(JSON.stringify(url.endsWith("/draft-1") ? verified
      : url.includes("/configuration/options") ? { insight_types: [{ id: "research", name: "Research" }], entities: [] }
      : url.includes("/configuration") ? { settings: { publication: { review_required: true } } } : []));
  }));
  render(<MemoryRouter><PublishInsight draft={matched} onClose={() => {}} /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Link to existing shared insight" }));
  await screen.findByText(/matching shared insight changed/);
  fireEvent.click(screen.getByRole("button", { name: "Reload saved draft" }));
  await waitFor(() => expect(screen.queryByText("This finding is already shared")).toBeNull());
  expect((screen.getByLabelText("Insight claim") as HTMLTextAreaElement).value).toBe(quote);
  expect((screen.getByRole("checkbox", { name: (name) => name.startsWith(`Select quote: ${quote} ·`) }) as HTMLInputElement).checked).toBe(true);
});

it("protects unsaved edits from a stale-draft reload", async () => {
  const fetchMock = vi.fn(async (url: string, options?: RequestInit) => options?.method === "PUT"
    ? new Response(JSON.stringify({ detail: "draft changed; reload before saving" }), { status: 409 })
    : new Response(JSON.stringify(url.includes("/configuration/options") ? { insight_types: [{ id: "research", name: "Research" }], entities: [] }
      : url.includes("/configuration") ? { settings: { publication: { review_required: true } } } : [])));
  vi.stubGlobal("fetch", fetchMock);
  render(<MemoryRouter><PublishInsight draft={verified} onClose={() => {}} /></MemoryRouter>);
  fireEvent.change(screen.getByLabelText("Insight claim"), { target: { value: quote + " Unsaved changes." } });
  fireEvent.click(screen.getByRole("button", { name: "Save private draft" }));
  await screen.findByText("draft changed; reload before saving");
  expect((screen.getByRole("button", { name: "Reload saved draft" }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByLabelText("Insight claim") as HTMLTextAreaElement).value).toBe(quote + " Unsaved changes.");
});

it("links an identical finding without sharing additional private evidence", async () => {
  const calls: { url: string; body?: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    calls.push({ url, body: options?.body ? JSON.parse(String(options.body)) : undefined });
    return new Response(JSON.stringify(url.endsWith("/publish") ? { insight_id: "already-shared" }
      : url.includes("/configuration/options") ? { insight_types: [{ id: "research", name: "Research" }], entities: [] }
      : url.includes("/configuration") ? { settings: { publication: { review_required: true } } } : []));
  }));
  render(<MemoryRouter><PublishInsight draft={{ ...verified, matching_insights: [{ id: "already-shared", revision: 4, claim: quote }] }} onClose={() => {}} /></MemoryRouter>);
  expect(screen.getByText("This finding is already shared")).toBeTruthy();
  expect((await screen.findByRole("button", { name: "Submit selected insight for review" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Link to existing shared insight" }));
  await screen.findByRole("link", { name: /Open shared insight/ });
  const request = calls.find((call) => call.url.endsWith("/publish"));
  expect(request?.body).toMatchObject({ link_existing_insight_id: "already-shared", expected_shared_revision: 4 });
  expect(request?.body.share_selected_evidence).toBeUndefined();
});

it("requires verification and explicit supporting-evidence consent before publishing", async () => {
  const fetchMock = vi.fn(async (url: string, options?: RequestInit) => {
    if (url.includes("/configuration/options")) return new Response(JSON.stringify({ insight_types: [{ id: "research", name: "Research" }], entities: [] }));
    if (url.includes("/configuration")) return new Response(JSON.stringify({ settings: { publication: { review_required: false } } }));
    if (url.includes("/evidence/search")) return new Response(JSON.stringify([{ id: "ev-private", quote, source_title: "Company announcement", requires_sharing: true }]));
    if (url.endsWith("/verify")) return new Response(JSON.stringify(verified));
    if (url.endsWith("/publish")) return new Response(JSON.stringify({ insight_id: "shared-1" }));
    if (options?.method === "POST") return new Response(JSON.stringify(draft));
    return new Response(JSON.stringify({}));
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<MemoryRouter><PublishInsight conversationId="private-chat" messageId="private-message" initialClaim={quote} onClose={() => {}} /></MemoryRouter>);
  expect((screen.getByRole("button", { name: "Publish to workspace" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(await screen.findByRole("checkbox", { name: (name) => name.startsWith(`Select quote: ${quote} ·`) }));
  fireEvent.click(screen.getByRole("button", { name: "Verify selected insight" }));
  await screen.findByText("Verified against the selected evidence.");
  expect((screen.getByRole("button", { name: "Publish to workspace" }) as HTMLButtonElement).disabled).toBe(true);
  expect(fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/publish"))).toHaveLength(0);
  fireEvent.click(screen.getByRole("checkbox", { name: /I approve sharing/ }));
  await waitFor(() => expect((screen.getByRole("button", { name: "Publish to workspace" }) as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(screen.getByRole("button", { name: "Publish to workspace" }));
  expect((await screen.findByRole("link", { name: /Open shared insight/ })).getAttribute("href")).toBe("/intel/insight/shared-1");
  const published = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/publish"));
  expect(JSON.parse(String(published?.[1]?.body))).toMatchObject({ confirm_workspace_publication: true, share_selected_evidence: true, expected_version: 2 });
});

it("review shows only selected draft content and offers explicit approval", async () => {
  const review = { ...verified, version: 3, status: "submitted" as const, is_owner: false, evidence_ids: undefined, allow_evidence_sharing: true };
  const fetchMock = vi.fn(async (url: string) => url.endsWith("/publish")
    ? new Response(JSON.stringify({ insight_id: "reviewed-1" }))
    : new Response(JSON.stringify(url.includes("/configuration/options") ? { insight_types: [{ id: "research", name: "Research" }], entities: [] } : { settings: { publication: { review_required: true } } })));
  vi.stubGlobal("fetch", fetchMock);
  render(<MemoryRouter><PublishInsight draft={review} onClose={() => {}} /></MemoryRouter>);
  expect((screen.getByRole("textbox", { name: "Insight claim" }) as HTMLTextAreaElement).disabled).toBe(true);
  expect(screen.queryByRole("button", { name: "Save private draft" })).toBeNull();
  await waitFor(() => expect((screen.getByRole("button", { name: "Approve and publish to workspace" }) as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(screen.getByRole("button", { name: "Approve and publish to workspace" }));
  await screen.findByRole("link", { name: /Open shared insight/ });
  expect(fetchMock.mock.calls.filter(([url]) => url.includes("/conversations"))).toHaveLength(0);
});

it("identifies a submitted correction and links its original insight for the reviewer", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ settings: { publication: { review_required: true } } }))));
  render(<MemoryRouter><PublishInsight draft={{ ...verified, status: "submitted", is_owner: false, supersedes_id: "original-1", expected_insight_revision: 2 }} onClose={() => {}} /></MemoryRouter>);
  expect(screen.getByText("Correction to revision 2.")).toBeTruthy();
  expect(screen.getByText(/preserves its earlier revision in history/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "View original insight →" }).getAttribute("href")).toBe("/intel/insight/original-1");
});

it("keeps a saved selected quote visible and removable when it is absent from search results", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(
    url.includes("/configuration/options") ? { insight_types: [{ id: "research", name: "Research" }], entities: [] }
    : url.includes("/configuration") ? { settings: { publication: { review_required: false } } }
    : url.includes("/intel/evidence/") ? { id: "ev-private", kind: "quote", value: quote, source: { title: "Saved source" } } : []))));
  render(<MemoryRouter><PublishInsight draft={draft} onClose={() => {}} /></MemoryRouter>);
  const selected = await screen.findByRole("checkbox", { name: (name) => name.startsWith(`Select quote: ${quote} ·`) });
  expect((selected as HTMLInputElement).checked).toBe(true);
  fireEvent.change(screen.getByRole("textbox", { name: "Search supporting evidence" }), { target: { value: "No search matches" } });
  await screen.findByText(/No additional matching source quotes/);
  expect((screen.getByRole("checkbox", { name: (name) => name.startsWith(`Select quote: ${quote} ·`) }) as HTMLInputElement).checked).toBe(true);
  fireEvent.click(selected);
  expect(screen.getByText(/0 quotes selected/)).toBeTruthy();
  expect((screen.getByRole("button", { name: "Verify selected insight" }) as HTMLButtonElement).disabled).toBe(true);
});

it("keeps the draft dialog open on Escape or backdrop clicks while saving", async () => {
  let finish!: (value: Response) => void;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => options?.method === "PUT" ? new Promise<Response>((resolve) => { finish = resolve; }) : new Response(JSON.stringify(
    url.includes("/configuration/options") ? { insight_types: [{ id: "research", name: "Research" }], entities: [] }
    : url.includes("/configuration") ? { settings: { publication: { review_required: false } } } : []))));
  const close = vi.fn();
  const { container } = render(<MemoryRouter><PublishInsight draft={{ ...draft, evidence_ids: [] }} onClose={close} /></MemoryRouter>);
  fireEvent.change(screen.getByRole("textbox", { name: "Insight claim" }), { target: { value: quote + " Revised." } });
  fireEvent.click(screen.getByRole("button", { name: "Save private draft" }));
  fireEvent.keyDown(document, { key: "Escape" });
  fireEvent.click(container.querySelector(".drawer-overlay")!);
  expect(close).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog")).toBeTruthy();
  await act(async () => { finish(new Response(JSON.stringify({ ...draft, version: 2 }))); });
  fireEvent.click(screen.getByRole("button", { name: /^Close$/ }));
  expect(close).toHaveBeenCalledTimes(1);
});
