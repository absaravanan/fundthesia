import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { AppProvider, useApp } from "../context";
import { useApi } from "../hooks";
import Login from "../pages/Login";
import { shareUrl, signInDestination } from "../sharedView";
import { setApiAsOf } from "../api";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); sessionStorage.clear(); localStorage.clear(); setApiAsOf(null); });
function View() {
  const { asOf, audience, setAsOf } = useApp();
  const { data } = useApi("/intel/reports");
  const location = useLocation();
  return <><p>{asOf ?? "live"} · {audience}</p><code>{location.search}</code><button onClick={() => setAsOf(null)}>Exit replay</button>{data && <span>Report loaded</span>}</>;
}
it("opens a shared replay and lens before the first research request, then clears replay without losing other filters", async () => {
  const fetch = vi.fn(async (_url: string) => new Response(JSON.stringify({})));
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter initialEntries={["/?as_of=2026-11-02T00%3A00%3A00Z&lens=ai_team&keep=yes"]}><AppProvider><View /></AppProvider></MemoryRouter>);
  await screen.findByText("Report loaded");
  expect(screen.getByText("2026-11-02T00:00:00.000Z · ai_team")).toBeTruthy();
  expect(fetch.mock.calls.some((args) => String(args[0]).includes("/intel/reports?as_of=2026-11-02T00%3A00%3A00.000Z"))).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Exit replay" }));
  await screen.findByText("live · ai_team");
  expect(screen.getByText(/keep=yes/).textContent).toContain("as_of=live");
  expect(sessionStorage.getItem("fundthesia_as_of")).toBeNull();
});
it("opens an explicit live link despite a recipient's saved replay date and strips only evidence drawer context", async () => {
  sessionStorage.setItem("fundthesia_as_of", "2026-01-01T00:00:00Z");
  const fetch = vi.fn(async (_url: string) => new Response(JSON.stringify({})));
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter initialEntries={["/?as_of=live&lens=investment"]}><AppProvider><View /></AppProvider></MemoryRouter>);
  await screen.findByText("Report loaded");
  expect(screen.getByText("live · investment")).toBeTruthy();
  expect(fetch.mock.calls.some((args) => String(args[0]) === "/api/intel/reports")).toBe(true);
  const url = new URL(shareUrl("https://research.test/intel/insight/id?ev=quote&keep=yes#section", null, "investment"));
  expect(url.searchParams.get("ev")).toBeNull();
  expect(url.searchParams.get("keep")).toBe("yes");
  expect(url.searchParams.get("as_of")).toBe("live");
  expect(url.hash).toBe("#section");
});
it("returns to the protected report after email sign-in instead of Today", async () => {
  const fetch = vi.fn(async (url: string) => new Response(JSON.stringify(
    url === "/api/auth/options" ? { email: true, google: true } :
    url === "/api/auth/otp" ? { challenge_id: "email-challenge" } : {}
  )));
  vi.stubGlobal("fetch", fetch);
  function Destination() { const location = useLocation(); return <p>{location.pathname + location.search}</p>; }
  render(<MemoryRouter initialEntries={[{ pathname: "/login", state: { from: "/intel/reports/research?as_of=2026-11-02&lens=ai_team" } }]}><Routes><Route path="/login" element={<Login />} /><Route path="/intel/reports/:id" element={<Destination />} /></Routes></MemoryRouter>);
  fireEvent.change(await screen.findByLabelText("Email address"), { target: { value: "reader@example.com" } });
  expect(screen.queryByText(/API token/i)).toBeNull();
  expect(screen.getByRole("link", { name: "Continue with Google" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Email a sign-in code" }));
  fireEvent.change(await screen.findByLabelText("Sign-in code"), { target: { value: "123456" } });
  fireEvent.click(screen.getByRole("button", { name: "Verify code" }));
  await waitFor(() => expect(screen.getByText("/intel/reports/research?as_of=2026-11-02&lens=ai_team")).toBeTruthy());
  expect(sessionStorage.getItem("fundthesia_return_to")).toBeNull();
});
it.each(["https://other.test", "//other.test", "/\\other.test", "/login", "/LOGIN", "/auth/callback", "/path\n"]) ("rejects unsafe or looping sign-in return destinations: %s", (value) => {
  expect(signInDestination(value)).toBe("/intel");
});
