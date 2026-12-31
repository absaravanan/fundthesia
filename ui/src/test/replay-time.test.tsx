import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { TopBar } from "../layout/WorkspaceControls";

const app = vi.hoisted(() => ({ audience: "investment", asOf: "2026-11-16T14:56:11.123Z", setAsOf: vi.fn(), setAudience: vi.fn() }));
vi.mock("../context", () => ({ useApp: () => app }));
afterEach(cleanup);

it("preserves an exact replay cutoff when Apply is clicked without changing it", () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("[]")));
  render(<MemoryRouter><TopBar /></MemoryRouter>);
  const input = screen.getByLabelText("As-of date and time (replay mode)") as HTMLInputElement;
  expect(input.validity.valid).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: /^Apply$/ }));
  expect(app.setAsOf).toHaveBeenCalledWith("2026-11-16T14:56:11.123Z");
  vi.unstubAllGlobals();
});
