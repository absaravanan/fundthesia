import { useLayoutEffect, useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useHotkeys } from "../hooks";

afterEach(cleanup);

it("has shortcuts ready at the paint boundary when content becomes available", () => {
  const open = vi.fn();
  function Keys({ enabled }: { enabled: boolean }) {
    useHotkeys({ o: open }, enabled);
    return enabled ? <p>Ready content</p> : null;
  }
  function View() {
    const [ready, setReady] = useState(false);
    // Input can arrive after the DOM is committed but before passive effects.
    useLayoutEffect(() => { if (ready) window.dispatchEvent(new KeyboardEvent("keydown", { key: "o" })); }, [ready]);
    return <><Keys enabled={ready} /><button onClick={() => setReady(true)}>Load content</button></>;
  }
  render(<View />);
  fireEvent.click(screen.getByRole("button", { name: "Load content" }));
  expect(open).toHaveBeenCalledTimes(1);
});
