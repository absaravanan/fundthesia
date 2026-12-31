import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ChatScreen from "../components/chat/ChatScreen";

vi.mock("@microsoft/fetch-event-source", () => ({ fetchEventSource: vi.fn(async () => {}) }));
let fetchMock: ReturnType<typeof vi.fn>;
beforeEach(() => {
  localStorage.clear();
  fetchMock = vi.fn(async (url: string) => {
    if (url.includes("quick-prompts")) return new Response(JSON.stringify([{ id: "p", text: "Explain this thesis" }]));
    if (url.includes("/conversations/old")) return new Response(JSON.stringify({ id: "old", audience: "investment", messages: [{ id: "m", role: "user", content: "Previously saved question", result: {} }], active_turn: null }));
    if (url.includes("/conversations/new")) return new Response(JSON.stringify({ id: "new", audience: "investment", messages: [], active_turn: null }));
    return new Response(JSON.stringify({ id: "new", turn_id: "t" }));
  });
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
function mount(url = "/intel/ask") { return render(<MemoryRouter initialEntries={[url]}><Routes><Route path="/intel/ask" element={<ChatScreen />} /><Route path="/intel/ask/:chatId" element={<ChatScreen />} /></Routes></MemoryRouter>); }

it("loads persisted conversation messages from the server", async () => {
  mount("/intel/ask/old");
  expect(await screen.findByText("Previously saved question")).toBeTruthy();
  expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/api/conversations/old"))).toBe(true);
});

it("does not submit while an IME composition is active", async () => {
  mount(); await screen.findByText("Explain this thesis");
  fireEvent.change(screen.getByLabelText("Message"), { target: { value: "研究" } });
  fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter", isComposing: true });
  expect(fetchMock.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(0);
});

it("creates a persisted conversation and deduplicated turn on send", async () => {
  mount(); await screen.findByText("Explain this thesis");
  fireEvent.change(screen.getByLabelText("Message"), { target: { value: "What changed?" } });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/conversations/new/messages"))).toBe(true));
  const [, request] = fetchMock.mock.calls.find(([url]) => String(url).includes("/conversations/new/messages"))!;
  const body = JSON.parse(request.body);
  expect(body.message).toBe("What changed?");
  expect(body.request_id).toMatch(/^[a-f0-9-]{36}$/);
});


it("copies the response the user sees when the preview abstains", async () => {
  const writeText = vi.fn(async () => {});
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  fetchMock.mockImplementation(async (url: string) => new Response(JSON.stringify(url.includes("quick-prompts") ? [] : {
    id: "old", audience: "investment", messages: [{ id: "a", role: "assistant", content: "[abstained: cache_miss] LLM_MODE=cache_only and no cached response", result: { abstained: true } }], active_turn: null
  })));
  mount("/intel/ask/old");
  const response = "A saved response is not available for this question. Live research is disabled in this preview.";
  await screen.findByText(response);
  fireEvent.click(screen.getByRole("button", { name: "Copy response" }));
  await waitFor(() => expect(writeText).toHaveBeenCalledWith(response));
});
