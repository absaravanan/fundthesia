import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { DebatePanel } from "../components/intel/DebatePanel";
import { EvidenceDrawer } from "../components/intel/EvidenceDrawer";
import { ForecastBlock } from "../components/intel/ForecastBlock";
import { InsightCard } from "../components/intel/InsightCard";
import { LineChart } from "../components/intel/LineChart";
import { Markdown } from "../components/intel/Markdown";
import { NothingMaterial } from "../components/intel/NothingMaterial";
import { RuleTable } from "../components/intel/RuleTable";
import { StatusBanner, StatusBanners } from "../components/intel/StatusBanner";
import { aiCard, debate, evidence, pmCard, reportBody, rule } from "./fixtures";

function Loc() {
  const l = useLocation();
  return <div data-testid="loc">{l.pathname + l.search}</div>;
}
function wrap(ui: ReactNode, url = "/") {
  return render(<MemoryRouter initialEntries={[url]}>{ui}<Loc /></MemoryRouter>);
}

let fetchMock: ReturnType<typeof vi.fn>;
beforeEach(() => {
  fetchMock = vi.fn(async (url: string) => {
    if (String(url).startsWith("/api/intel/evidence/")) return new Response(JSON.stringify(evidence), { status: 200 });
    return new Response(JSON.stringify({ id: "fu-1" }), { status: 200 });
  });
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => { vi.unstubAllGlobals(); });

describe("InsightCard", () => {
  it("PM variant shows tier, badges, tickers with direction, pillar chips, why-line and suggested step", () => {
    wrap(<InsightCard card={pmCard} variant="pm" />);
    const card = screen.getByTestId("insight-card");
    expect(card.getAttribute("data-variant")).toBe("pm");
    expect(within(card).getByText("critical")).toBeTruthy();
    expect(within(card).getByText(/NEW/)).toBeTruthy();
    expect(within(card).getByText(/Analysis disagrees/)).toBeTruthy();
    const dcop = within(card).getByTitle(/DCOP: up · held/);
    expect(dcop.textContent).toContain("▲");
    expect(within(card).getByTitle(/CHIP1: down/).textContent).toContain("▼");
    expect(within(card).getByTitle(/T3 financing_quality: up/)).toBeTruthy();
    expect(within(card).getByTestId("why-line").textContent).toMatch(/row M-03 · “compute deal, filing, holding” · 3 sources · lead 2d/);
    expect(within(card).getByText(/Check prepaid share/)).toBeTruthy();
    expect(within(card).queryByTestId("verdict")).toBeNull();
    expect(within(card).getByRole("link", { name: pmCard.claim! }).getAttribute("href")).toBe("/intel/insight/ins-001");
  });

  it("AI variant shows verdict, effort, licence, benchmarks and a copyable how-to-try snippet", () => {
    wrap(<InsightCard card={aiCard} variant="ai" />);
    const card = screen.getByTestId("insight-card");
    expect(within(card).getByTestId("verdict").textContent).toBe("ADOPT");
    expect(within(card).getByText("Apache-2.0")).toBeTruthy();
    expect(within(card).getByText(/mmlu \+2\.1/)).toBeTruthy();
    expect(within(card).getByText(/labb serve labb-70b/)).toBeTruthy();
    expect(within(card).getByRole("button", { name: /Copy/ })).toBeTruthy();
    expect(within(card).getByText(/Some claims unverified/)).toBeTruthy();
    expect(within(card).getByText(/UPDATE|Growing source coverage/)).toBeTruthy();
    expect(card.className).toContain("st-caveated");
    expect(within(card).queryByTitle(/DCOP/)).toBeNull();
  });
});

describe("NothingMaterial", () => {
  it("renders the calm sentinel with counts and a link to Filtered", () => {
    wrap(<NothingMaterial nm={{ reviewed: 214, filtered: 9, since: "2026-11-13T07:00:00Z" }} />);
    const el = screen.getByTestId("nothing-material");
    expect(el.textContent).toMatch(/No material findings in reviewed items since/);
    expect(el.textContent).toMatch(/214 items reviewed, 9 excluded/);
    expect(within(el).getByRole("link").getAttribute("href")).toBe("/intel/filtered");
  });
  it("renders nothing when there is no sentinel", () => {
    const { container } = wrap(<NothingMaterial nm={null} />);
    expect(container.querySelector("[data-testid=nothing-material]")).toBeNull();
  });
});

describe("ForecastBlock", () => {
  it("labels probabilities uncalibrated (n/30) until enough forecasts settle", () => {
    wrap(<ForecastBlock f={{ ticker: "DCOP", direction: "up", horizon_days: 20, reliability: { calibrated: false, settled: 12, needed: 30 } }} lean="bull" p={0.62} />);
    expect(screen.getByText("Predictive accuracy not yet established (12/30)")).toBeTruthy();
    expect(screen.getByText(/Model estimate 62%/)).toBeTruthy();
    expect(screen.getByLabelText("up").textContent).toBe("▲");
  });
  it("shows the reliability bucket once calibrated", () => {
    wrap(<ForecastBlock f={{ ticker: "DCOP", direction: "down", reliability: { calibrated: true, settled: 41, hit_rate: 0.64 } }} />);
    expect(screen.getByText(/were right/).textContent).toMatch(/64%.*n=41/);
    expect(screen.queryByText(/uncalibrated/)).toBeNull();
  });
  it("shows the withheld state when verification failed", () => {
    wrap(<ForecastBlock f={{ withheld: "failed verification" }} />);
    expect(screen.getByTestId("forecast-withheld").textContent).toMatch(/withheld: failed verification/);
  });
});

describe("EvidenceDrawer", () => {
  it("opens from ?ev=, highlights the verbatim quote in context, shows lineage, and closes on Esc", async () => {
    wrap(<EvidenceDrawer />, "/intel/insight/ins-001?ev=ev-1a2b");
    const ctx = await screen.findByTestId("ev-context");
    expect(ctx.querySelector("mark")?.textContent).toBe("50 MW of capacity");
    expect(ctx.textContent).toMatch(/deliver 50 MW of capacity to Lab A/);
    expect(fetchMock).toHaveBeenCalledWith("/api/intel/evidence/ev-1a2b", expect.anything());
    expect(screen.getByRole("dialog").getAttribute("aria-modal")).toBe("true");
    expect(screen.getByText(/Lineage/)).toBeTruthy();
    expect(document.activeElement?.getAttribute("aria-label")).toBe("Close evidence drawer");
    act(() => { fireEvent.keyDown(document, { key: "Escape" }); });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByTestId("loc").textContent).toBe("/intel/insight/ins-001");
  });
  it("is closed without ?ev=", () => {
    wrap(<EvidenceDrawer />, "/intel");
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("DebatePanel", () => {
  it("identifies an owner's personal debate separately from workspace shadow measurement", () => {
    wrap(<DebatePanel debate={{ ...debate, visibility: "private" }} />);
    expect(screen.getByText("Private analysis · Does not change the shared insight.")).toBeTruthy();
    expect(screen.queryByText("Evaluation only · Not used in published analysis")).toBeNull();
  });
  it("renders symmetric columns with icons and labels, struck arguments collapsed with reasons, and the shadow label", () => {
    wrap(<DebatePanel debate={debate} insightId="ins-001" />);
    const bull = screen.getByTestId("debate-bull");
    const bear = screen.getByTestId("debate-bear");
    expect(bull.textContent).toMatch(/▲ bull case/);
    expect(bear.textContent).toMatch(/▼ bear case/);
    expect(within(bull).getAllByRole("listitem")).toHaveLength(2);
    expect(within(bull).getAllByRole("button", { name: /Open evidence/ }).length).toBeGreaterThan(0);
    expect(screen.getByText("Evaluation only · Not used in published analysis")).toBeTruthy();
    const struck = screen.getByTestId("struck");
    expect(struck.hasAttribute("open")).toBe(false);
    expect(struck.textContent).toMatch(/Excluded arguments \(2\)/);
    expect(struck.textContent).toMatch(/uncited/);
    expect(struck.textContent).toMatch(/number off by 14%/);
    expect(screen.getByText(/bull wrong if/)).toBeTruthy();
    expect(screen.getByText(/Model estimate 62%/)).toBeTruthy();
  });
  it("crux watch toggle posts a watch condition", async () => {
    wrap(<DebatePanel debate={debate} insightId="ins-001" />);
    const btn = screen.getByRole("button", { name: "Monitor updates" });
    fireEvent.click(btn);
    await waitFor(() => expect(screen.getByRole("button", { name: /Monitoring ✓/ })).toBeTruthy());
    const call = fetchMock.mock.calls.find((c) => c[0] === "/api/intel/watch");
    expect(call).toBeTruthy();
    expect(JSON.parse(call![1].body)).toMatchObject({ text: "Q3 delivery of 50 MW on schedule?", kind: "crux", insight_id: "ins-001" });
  });
});

describe("StatusBanner", () => {
  it.each([["replay", "Replay"], ["stale", "Stale data"], ["budget", "Research limited by budget"], ["shadow", "Evaluation only"]])("%s banner has an icon and a text label", (kind, label) => {
    render(<StatusBanner kind={kind} text="details" />);
    const el = screen.getByText("details").closest(".banner")!;
    expect(el.getAttribute("data-kind")).toBe(kind);
    expect(el.textContent).toContain(label);
  });
  it("can hide the replay banner when the app-wide replay bar is shown", () => {
    render(<StatusBanners banners={[{ kind: "replay", text: "as of x" }, { kind: "stale", text: "X API last synced 9h ago" }]} hideReplay />);
    expect(screen.queryByText("as of x")).toBeNull();
    expect(screen.getByText(/9h ago/)).toBeTruthy();
  });
});

describe("RuleTable", () => {
  it("renders rows with conditions, outputs, rationale, hit counts and sensitivity", () => {
    render(<RuleTable rule={rule} />);
    const t = screen.getByTestId("rule-materiality");
    expect(t.textContent).toMatch(/hit policy: first/);
    expect(screen.getByText("M-03")).toBeTruthy();
    expect(screen.getByText(/type = compute_deal ∧ authority = filing ∧ exposure = holding/)).toBeTruthy();
    expect(screen.getByText("tier=critical")).toBeTruthy();
    expect(screen.getByText("compute deal, filing, holding")).toBeTruthy();
    expect(screen.getByText("any")).toBeTruthy();
    expect(screen.getByText("340")).toBeTruthy();
    expect(t.textContent).toMatch(/352 hits/);
    expect(t.textContent).toMatch(/Kendall τ\s*0\.910/);
  });
});

describe("Markdown", () => {
  it("renders headings, lists, bold, safe links, footnotes and citation chips; never raw HTML", () => {
    const { container } = wrap(<Markdown text={reportBody} />);
    expect(container.querySelector("h1")?.textContent).toBe("Morning note");
    const chips = screen.getAllByRole("button", { name: /Open evidence/ });
    expect(chips.map((c) => c.textContent)).toEqual(["[ev-1a2b]", "[ev-3c4d]", "[ev-5e6f]"]);
    expect(container.querySelector("strong")?.textContent).toBe("Bold call");
    expect(screen.getByRole("link", { name: "the filing" }).getAttribute("href")).toBe("https://example.com/filing");
    expect(screen.queryByRole("link", { name: "bad" })).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(container.textContent).toContain('<script>alert("x")</script>');
    expect(container.querySelector("sup a")?.getAttribute("href")).toBe("#fn-1");
    expect(container.querySelector(".footnotes")?.textContent).toMatch(/DCOP 8-K, 10 Nov 2026/);
  });
  it("citation chip opens the evidence drawer via ?ev=", () => {
    wrap(<Markdown text="See [ev-9z9z]." />, "/intel/reports/r1");
    fireEvent.click(screen.getByRole("button", { name: "Open evidence ev-9z9z" }));
    expect(screen.getByTestId("loc").textContent).toBe("/intel/reports/r1?ev=ev-9z9z");
  });
});


describe("LineChart", () => {
  it("distinguishes endpoints when a KPI history spans different years", () => {
    const view = render(<LineChart series={[{ name: "Compute", points: [{ x: "2025-11-01", y: 2 }, { x: "2026-11-01", y: 5.6 }] }]} />);
    const labels = Array.from(view.container.querySelectorAll("svg text")).map((el) => el.textContent);
    expect(labels).toContain("1 Nov 2025");
    expect(labels).toContain("1 Nov 2026");
  });
});

it("distinguishes missing historical sources from derived evidence", async () => {
  fetchMock.mockResolvedValue(new Response(JSON.stringify({ ...evidence, source: null, context: null, source_missing: true })));
  wrap(<EvidenceDrawer />, "/?ev=" + evidence.id);
  expect(await screen.findByText(/Original source item is unavailable/)).toBeTruthy();
  expect(screen.queryByText("No stored source item (derived evidence).")).toBeNull();
});

it("explains unavailable source versions and withheld lineage without claiming derived evidence", async () => {
  fetchMock.mockResolvedValue(new Response(JSON.stringify({ ...evidence, source: null, context: null, source_unavailable: true, lineage: { id: evidence.id, inputs: [{ id: "future-parent", unavailable: true }] } })));
  wrap(<EvidenceDrawer />, "/?ev=" + evidence.id);
  expect(await screen.findByText(/original source version is unavailable/i)).toBeTruthy();
  expect(screen.getByText(/^· unavailable at this time$/)).toBeTruthy();
  expect(screen.queryByText("No stored source item (derived evidence).")).toBeNull();
});
