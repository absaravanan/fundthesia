import { fireEvent, screen } from "@testing-library/react";

// jsdom has no layout scrolling; Radix scrolls the focused option in real browsers.
function prepareSelect() {
  if (!HTMLElement.prototype.scrollIntoView) HTMLElement.prototype.scrollIntoView = () => {};
}
export function openSelect(trigger: HTMLElement) {
  prepareSelect();
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
}
export function chooseSelect(trigger: HTMLElement, value: string) {
  openSelect(trigger);
  const option = screen.getAllByRole("option").find(item => item.getAttribute("data-value") === value);
  if (!option) throw new Error(`No dropdown choice for ${value}`);
  fireEvent.click(option);
}
