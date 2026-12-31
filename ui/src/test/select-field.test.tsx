import { useRef } from "react";
import { useModalFocus } from "../hooks";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SelectField, SelectOption } from "../components/SelectField";
import { chooseSelect, openSelect } from "./select-helpers";
afterEach(cleanup);

it("submits real values and supports clearing to an empty choice", () => {
  render(<form aria-label="Preferences"><SelectField name="focus" aria-label="Focus" defaultValue="investment"><SelectOption value="">All focuses</SelectOption><SelectOption value="investment">Investment</SelectOption><SelectOption value="technical">Technical</SelectOption></SelectField></form>);
  const form = screen.getByRole("form") as HTMLFormElement;
  const trigger = screen.getByRole("combobox", { name: "Focus" });
  expect(new FormData(form).get("focus")).toBe("investment");
  chooseSelect(trigger, "technical");
  expect(trigger.textContent).toBe("Technical");
  expect(new FormData(form).get("focus")).toBe("technical");
  chooseSelect(trigger, "");
  expect(trigger.textContent).toBe("All focuses");
  expect(new FormData(form).get("focus")).toBe("");
  expect(Array.from(document.querySelectorAll("select")).every(select => select.getAttribute("aria-hidden") === "true" && select.tabIndex === -1)).toBe(true);
});
it("keeps controlled selections, handles numeric choices and closes on Escape", () => {
  const change = vi.fn();
  const view = render(<SelectField aria-label="Window" value={7} onValueChange={change}><SelectOption value={7}>7 days</SelectOption><SelectOption value={14}>14 days</SelectOption></SelectField>);
  const trigger = screen.getByRole("combobox", { name: "Window" });
  chooseSelect(trigger, "14");
  expect(change).toHaveBeenCalledWith("14");
  view.rerender(<SelectField aria-label="Window" value={14} onValueChange={change}><SelectOption value={7}>7 days</SelectOption><SelectOption value={14}>14 days</SelectOption></SelectField>);
  expect(trigger.textContent).toBe("14 days");
  openSelect(trigger);
  fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });
  expect(screen.queryByRole("listbox")).toBeNull();
});
it("uses the first choice in unconfigured forms and respects disabled fields", () => {
  render(<form><SelectField aria-label="Source type" name="source"><SelectOption value="page_diff">Web page</SelectOption><SelectOption value="rss">RSS</SelectOption></SelectField><SelectField aria-label="Role" disabled value="viewer"><SelectOption value="viewer">Viewer</SelectOption></SelectField></form>);
  expect(screen.getByRole("combobox", { name: "Source type" }).textContent).toBe("Web page");
  expect((screen.getByRole("combobox", { name: "Role" }) as HTMLButtonElement).disabled).toBe(true);
});

it("dismisses a dropdown with Escape while keeping its parent dialog open", () => {
  const close = vi.fn();
  function Dialog() {
    const modal = useRef<HTMLDivElement>(null);
    useModalFocus(modal, true, close);
    return <div ref={modal} role="dialog" aria-label="Edit finding"><SelectField aria-label="Type" value="research"><SelectOption value="research">Research</SelectOption><SelectOption value="pricing">Pricing</SelectOption></SelectField></div>;
  }
  render(<Dialog />);
  openSelect(screen.getByRole("combobox", { name: "Type" }));
  fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(screen.getByRole("dialog", { name: "Edit finding" })).toBeTruthy();
  expect(close).not.toHaveBeenCalled();
});
