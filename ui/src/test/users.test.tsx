import { chooseSelect, openSelect } from "./select-helpers";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Users from "../pages/admin/Users";

let administrator = true;
const config = {
  navigation: [],
  workspace: { id: "research", name: "Research" }, permissions: { manage_settings: true },
  settings: { default_audience: "credit", audiences: [{ id: "credit", name: "Credit committee" }, { id: "ops", name: "Operations" }] },
};
vi.mock("../context", () => ({ useApp: () => ({ configuration: { ...config, permissions: { manage_settings: administrator } }, me: { user_id: "alice", role: administrator ? "admin" : "analyst", permissions: administrator ? ["console:manage_users"] : [] }, tokenValue: "admin", toast: vi.fn() }) }));
const alice = { user_id: "alice", name: "Alice", email: "alice@example.org", role: "admin", read_only: false, account_read_only: false, audiences: null };
const bob = { user_id: "bob", name: "Bob", email: "bob@example.org", role: "analyst", read_only: false, account_read_only: false, audiences: ["credit"] };
afterEach(() => { cleanup(); vi.unstubAllGlobals(); administrator = true; });
function mount() { render(<MemoryRouter><Users /></MemoryRouter>); }
function mockFetch(handler?: (url: string, options: RequestInit) => Response) {
  const fetcher = vi.fn(async (url: string, options: RequestInit = {}) => handler?.(url, options) ?? new Response(JSON.stringify([alice, bob])));
  vi.stubGlobal("fetch", fetcher); return fetcher;
}
it("explains restricted access without requesting the member directory", async () => {
  administrator = false; const fetcher = mockFetch(); mount();
  expect(screen.getByText("Administrator access required")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Add member" })).toBeNull();
  expect(fetcher).not.toHaveBeenCalled();
});
it("finds members by email and protects the acting administrator", async () => {
  mockFetch(); mount(); await screen.findByText("Alice (you)");
  const row = screen.getByText("Alice (you)").closest("tr")!;
  expect((within(row).getByRole("button", { name: "Edit access" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(row).getByRole("button", { name: "Remove" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Search members"), { target: { value: "bob@example" } });
  expect(screen.queryByText("Alice (you)")).toBeNull(); expect(screen.getByText("Bob")).toBeTruthy();
});
it("creates or attaches an account by email with explicit audience grants", async () => {
  const fetcher = mockFetch(); mount(); await screen.findByText("Bob");
  fireEvent.click(screen.getByRole("button", { name: "Add member" }));
  const form = screen.getByRole("form", { name: "Add member" });
  fireEvent.change(within(form).getByLabelText("Email"), { target: { value: "new@example.org" } });
  fireEvent.change(within(form).getByLabelText("Name (required for a new account)"), { target: { value: "New Person" } });
  chooseSelect(within(form).getByLabelText("Role"), "operator");
  fireEvent.click(within(form).getByRole("button", { name: "Add member" }));
  await waitFor(() => expect(screen.queryByRole("form", { name: "Add member" })).toBeNull());
  const call = fetcher.mock.calls.find(([, o]) => o?.method === "POST")!;
  expect(call[0]).toBe("/api/workspaces/research/members");
  expect(JSON.parse(String(call[1]?.body))).toEqual({ name: "New Person", email: "new@example.org", role: "operator", read_only: false, audiences: ["credit"] });
});
it("saves role, read-only and all-audience access to the selected workspace member", async () => {
  const fetcher = mockFetch(); mount(); await screen.findByText("Bob");
  fireEvent.click(within(screen.getByText("Bob").closest("tr")!).getByRole("button", { name: "Edit access" }));
  const form = screen.getByRole("form", { name: "Edit member access" });
  chooseSelect(within(form).getByLabelText("Role"), "viewer");
  fireEvent.click(within(form).getByLabelText("Workspace read-only"));
  fireEvent.click(within(form).getByLabelText("All configured audiences"));
  fireEvent.click(within(form).getByRole("button", { name: "Save access" }));
  await waitFor(() => expect(screen.queryByRole("form", { name: "Edit member access" })).toBeNull());
  const call = fetcher.mock.calls.find(([, o]) => o?.method === "PUT")!;
  expect(call[0]).toBe("/api/workspaces/research/members/bob");
  expect(JSON.parse(String(call[1]?.body))).toEqual({ user_id: "bob", role: "viewer", read_only: true, audiences: null });
});
it("requires confirmation before removing access and presents server failures", async () => {
  const fetcher = mockFetch((_url, o) => o.method === "DELETE" ? new Response(JSON.stringify({ detail: "workspace requires at least one administrator" }), { status: 409 }) : new Response(JSON.stringify([alice, bob])));
  mount(); await screen.findByText("Bob");
  fireEvent.click(within(screen.getByText("Bob").closest("tr")!).getByRole("button", { name: "Remove" }));
  expect(fetcher.mock.calls.some(([, o]) => o?.method === "DELETE")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Confirm removal" }));
  expect((await screen.findByRole("alert")).textContent).toContain("at least one administrator");
});
it("offers retry when the directory is unavailable", async () => {
  mockFetch(() => new Response(JSON.stringify({ detail: "Directory unavailable" }), { status: 503 })); mount();
  await screen.findByRole("alert"); expect(screen.getByRole("button", { name: "Retry members" })).toBeTruthy();
});
