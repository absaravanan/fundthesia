import { Fragment, useState } from "react";
import { num, str, usd } from "../../format";
import { CitationChip } from "./CitationChip";
import { StepUnits } from "./StepUnits";

export interface StepT {
  step: string; kind?: string; status?: string; in?: number | null; out?: number | null; cost_usd?: number | null;
  error?: string | null; detail?: unknown; fan_index?: number | null; ms?: number | null;
}

export function statusClass(s?: string | null): string {
  const v = String(s ?? "").toLowerCase();
  if (["completed", "done", "succeeded", "success", "ok", "verified"].includes(v)) return "s-ok";
  if (["running", "started", "in_progress"].includes(v)) return "s-run";
  if (["failed", "error", "dead", "timeout", "timed_out"].includes(v)) return "s-bad";
  if (["skipped", "cancelled", "canceled", "abstained"].includes(v)) return "s-skip";
  return "s-wait";
}
const ICON: Record<string, string> = { "s-ok": "✓", "s-run": "◌", "s-bad": "✕", "s-skip": "–", "s-wait": "·" };

/** Steps as a status-coloured flow. Fan-out children (fan_index != null) are grouped under their step. */
export function RunTrace({ steps, runId }: { steps: StepT[]; runId?: string }) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const main = steps.filter((s) => s.fan_index == null);
  const fans = new Map<string, StepT[]>();
  steps.filter((s) => s.fan_index != null).forEach((s) => fans.set(s.step, [...(fans.get(s.step) ?? []), s]));
  const order = main.length ? main : Array.from(fans.keys()).map((k) => ({ step: k, status: fans.get(k)?.[0]?.status } as StepT));
  if (!order.length) return <div className="small muted">No steps recorded yet.</div>;
  return (
    <div className="dag" data-testid="run-trace">
      {order.map((s, i) => {
        const cls = statusClass(s.status);
        const kids = fans.get(s.step) ?? [];
        const kidsBad = kids.filter((k) => statusClass(k.status) === "s-bad").length;
        return (
          <Fragment key={`${s.step}-${i}`}>
            {i > 0 && <div className="conn" aria-hidden>│<br />▼</div>}
            <div className={`node ${cls}`}>
              <span aria-hidden>{ICON[cls]}</span>
              <b className="mono">{s.step}</b>
              {s.kind && <span className="badge">{s.kind}</span>}
              <span className="small muted">{s.status ?? "pending"}</span>
              <span className="grow" />
              {(s.in != null || s.out != null) && <span className="num muted">{num(s.in)} → {num(s.out)}</span>}
              {s.ms != null && <span className="num muted">{num(s.ms)} ms</span>}
              {s.cost_usd != null && <span className="num muted">{usd(s.cost_usd, 4)}</span>}
              {kids.length > 0 && <span className="badge">fan ×{kids.length}{kidsBad ? ` · ${kidsBad} failed` : ""}</span>}
              {s.error && <div style={{ flexBasis: "100%" }} className="small" role="alert"><span style={{ color: "var(--bear)" }}>error:</span> {s.error}</div>}
              {s.detail != null && str(s.detail) !== "{}" && (
                <details style={{ flexBasis: "100%" }}><summary>detail</summary><pre className="small" style={{ whiteSpace: "pre-wrap", margin: 0 }}>{JSON.stringify(s.detail, null, 2)}</pre></details>
              )}
              {runId && (
                <details style={{ flexBasis: "100%" }} open={!!open[s.step]} onToggle={(e) => { const isOpen = (e.currentTarget as HTMLDetailsElement).open; setOpen((o) => (o[s.step] === isOpen ? o : { ...o, [s.step]: isOpen })); }}>
                  <summary>Inputs and outputs</summary>
                  {open[s.step] && <StepUnits runId={runId} step={s.step} />}
                </details>
              )}
            </div>
          </Fragment>
        );
      })}
    </div>
  );
}

export interface ToolStepT { tool?: string; args?: unknown; ms?: number | null; rows?: number | null; ev?: string | string[] | null; error?: string }

/** Agent tool calls: dotted tool name, args, ms, rows, ev ids. */
export function ToolSteps({ steps }: { steps?: ToolStepT[] | null }) {
  if (!steps?.length) return null;
  return (
    <div className="steps" aria-label="Tool calls">
      {steps.map((s, i) => {
        const evs = Array.isArray(s.ev) ? s.ev : s.ev ? [s.ev] : [];
        const args = s.args == null ? "" : typeof s.args === "string" ? s.args : JSON.stringify(s.args);
        return (
          <div className="toolstep" key={i}>
            <span aria-hidden>⚙</span><span className="tn">{s.tool ?? "tool"}</span>
            {args && <span title={args}>({args.length > 90 ? `${args.slice(0, 90)}…` : args})</span>}
            {s.ms != null && <span>{num(s.ms)} ms</span>}
            {s.rows != null && <span>{num(s.rows)} rows</span>}
            {evs.map((e) => <CitationChip key={e} ev={e} />)}
            {s.error && <span style={{ color: "var(--bear)" }}>error: {s.error}</span>}
          </div>
        );
      })}
    </div>
  );
}
