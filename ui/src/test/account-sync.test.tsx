import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { AppProvider, useApp } from "../context";

afterEach(() => {
  cleanup(); vi.unstubAllGlobals(); localStorage.clear();
  window.history.replaceState(null, "", "/");
});

function PrivateEditor() {
  const [text, setText] = useState("");
  return <input aria-label="Private draft" value={text} onChange={(e) => setText(e.target.value)} />;
}
function AccountView() {
  const { authReady, me } = useApp();
  if (!authReady) return <p>Checking account</p>;
  return me ? <><p>{me.user_id}</p><PrivateEditor /></> : <p>Sign in required</p>;
}

function SharedConfigurationView() {
  const { configuration, workspaceChange, readOnly } = useApp();
  return configuration ? <><p>Configuration {configuration.revision}</p><p>{workspaceChange}</p><button disabled={readOnly}>Change shared data</button><PrivateEditor /></> : <p>Loading workspace</p>;
}

it("notifies an open workspace of shared configuration changes without discarding unsaved private work", async () => {
  window.history.replaceState(null, "", "/w/credit/intel/ask");
  let revision = 1;
  const me = { user_id: "Alice", workspace_id: "credit", role: "admin", audiences: ["credit"], read_only: false };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.endsWith("/auth/me")) return new Response(JSON.stringify(me));
    if (url.endsWith("/configuration")) return new Response(JSON.stringify({ revision, catalog_hash: `catalog-${revision}`, me,
      workspace: { id: "credit", name: "Credit", status: "active", runtime_ready: true },
      settings: { audiences: [{ id: "credit", name: "Credit committee" }], default_audience: "credit" } }));
    return new Response(JSON.stringify([{ id: "credit", name: "Credit", status: "active", runtime_ready: true }]));
  }));
  render(<MemoryRouter><AppProvider><SharedConfigurationView /></AppProvider></MemoryRouter>);
  await screen.findByText("Configuration 1");
  fireEvent.change(screen.getByLabelText("Private draft"), { target: { value: "Keep this unsaved private analysis" } });
  revision = 2;
  fireEvent.focus(window);
  await screen.findByText(/Shared workspace configuration changed/);
  expect(screen.getByRole("button", { name: "Change shared data" })).toHaveProperty("disabled", true);
  expect((screen.getByLabelText("Private draft") as HTMLInputElement).value).toBe("Keep this unsaved private analysis");
  expect(screen.getByText("Configuration 1")).toBeTruthy();
});

it("clears private view state while checking an account changed in another tab, including sign-out", async () => {
  window.history.replaceState(null, "", "/workspaces");
  localStorage.setItem("fundthesia_token", "account-a");
  let resolveIdentity: (value: Response) => void = () => {};
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.endsWith("/auth/me")) {
      if (localStorage.getItem("fundthesia_token") === "account-a") return new Response(JSON.stringify({ user_id: "Alice" }));
      return new Promise<Response>((resolve) => { resolveIdentity = resolve; });
    }
    return new Response("[]");
  }));
  render(<MemoryRouter><AppProvider><AccountView /></AppProvider></MemoryRouter>);
  await screen.findByText("Alice");
  fireEvent.change(screen.getByLabelText("Private draft"), { target: { value: "Alice's unsaved research" } });
  localStorage.setItem("fundthesia_token", "account-b");
  fireEvent(window, new StorageEvent("storage", { key: "fundthesia_token", newValue: "account-b", storageArea: localStorage }));
  await screen.findByText("Checking account");
  expect(screen.queryByDisplayValue("Alice's unsaved research")).toBeNull();
  resolveIdentity(new Response(JSON.stringify({ user_id: "Bob" })));
  await screen.findByText("Bob");
  expect((screen.getByLabelText("Private draft") as HTMLInputElement).value).toBe("");
  localStorage.setItem("fundthesia_token", "signed-out");
  fireEvent(window, new StorageEvent("storage", { key: "fundthesia_token", newValue: "signed-out", storageArea: localStorage }));
  await screen.findByText("Checking account");
  resolveIdentity(new Response(JSON.stringify({ detail: "Not signed in" }), { status: 401 }));
  await screen.findByText("Sign in required");
  expect(screen.queryByText("Bob")).toBeNull();
});

it("uses the configured default lens when no personal lens is saved", async () => {
  window.history.replaceState(null, "", "/w/credit/intel");
  const me = { user_id: "Alice", workspace_id: "credit", role: "analyst", audiences: ["general", "credit"] };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(url.endsWith("/auth/me") ? me
    : url.endsWith("/configuration") ? { revision: 1, me, workspace: { id: "credit", name: "Credit" },
      settings: { default_audience: "credit", audiences: [{ id: "general", name: "General" }, { id: "credit", name: "Credit" }] } }
    : [{ id: "credit", status: "active" }]))));
  function Lens() { const { audience, configuration } = useApp(); return configuration ? <p>Selected: {audience}</p> : null; }
  render(<MemoryRouter><AppProvider><Lens /></AppProvider></MemoryRouter>);
  await screen.findByText("Selected: credit");
});
