import { ResearchAction } from "./ResearchAction";
import { useEffect, useRef, useState } from "react";
import { ThumbsUp, ThumbsDown, ChevronDown } from "lucide-react";
import { Link } from "react-router";
import { useApp } from "../../context";
import { obj, str, usd } from "../../format";
import { useAction } from "../../hooks";
import { Menu } from "../ui";
import { createWatch, DOWN_REASONS, requestDeepDive, sendFeedback, sendMute } from "./actions";

/** Confirm card shown when a deep dive (or action tool) needs approval (409). */
export function ConfirmCard({ detail, title = "Investigation needs approval", onConfirm, onCancel, busy = false }: {
  detail: Record<string, unknown>; title?: string; onConfirm: () => void; onCancel: () => void; busy?: boolean;
}) {
  const deepDive = detail.tool === "action_request_deep_dive";
  const shown = Object.entries(detail).filter(([k]) => !["needs_approval", "approval_token", ...(deepDive ? ["tool", "args"] : [])].includes(k));
  return (
    <div className="panel confirm" role="alertdialog" aria-label={title} data-modal-open>
      <div className="label" style={{ color: "var(--ai)", marginBottom: 6 }}>⚠ {title}</div>
      {deepDive && <p className="small">Create a detailed research memo using analysts, evidence checks and a review of both sides.
        {obj(detail.args).insight_id ? <> <Link to={`/intel/insight/${encodeURIComponent(str(obj(detail.args).insight_id))}`}>View the insight</Link>.</> : null}
        {obj(detail.args).question ? <> Question: {str(obj(detail.args).question)}</> : null}</p>}
      {shown.length > 0 && (
        <dl className="kv">{shown.map(([k, v]) => [<dt key={`k${k}`}>{k === "est_usd" ? "Estimated cost" : k}</dt>,
          <dd key={`v${k}`}>{/cost|usd/.test(k) && typeof v === "number" ? usd(v) : str(v)}</dd>])}</dl>
      )}
      <div className="row" style={{ marginTop: 8 }}>
        <button className="primary" disabled={busy} onClick={onConfirm}>{busy ? "Queueing…" : "Approve and run"}</button>
        <button disabled={busy} onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

/** Deep-dive launcher with the 409 confirm flow. */
export function useDeepDive() {
  const act = useAction();
  const { toast, readOnly, asOf } = useApp();
  const writable = useRef(false);
  writable.current = !readOnly && !asOf;
  const [pending, setPending] = useState<{ body: { insight_id?: string; question?: string }; detail: Record<string, unknown> } | null>(null);
  const sending = useRef(false);
  const [busy, setBusy] = useState(false);
  const [started, setStarted] = useState<string | null>(null);
  const run = async (body: { insight_id?: string; question?: string }, approved = false, approvalToken?: string) => {
    if (sending.current || !writable.current) return;
    sending.current = true; setBusy(true);
    let r;
    try { r = await act(() => requestDeepDive(body, approved, approvalToken)); }
    finally { sending.current = false; setBusy(false); }
    if (!r || !writable.current) return;
    if ("needs_approval" in r) { setPending({ body, detail: r.needs_approval }); return; }
    setPending(null);
    const id = r.task_id ?? r.run_id ?? "";
    setStarted(id);
    toast(`Investigation queued${id ? ` (${id})` : ""}`, "ok");
  };
  useEffect(() => { if (readOnly || asOf) setPending(null); }, [readOnly, asOf]);
  const card = pending && !readOnly && !asOf
    ? <ConfirmCard busy={busy} detail={pending.detail} onConfirm={() => run(pending.body, true, String(pending.detail.approval_token ?? ""))} onCancel={() => setPending(null)} />
    : started ? <div className="small muted">Investigation queued · <Link to={`/intel/tasks/${encodeURIComponent(started)}`}>View research task →</Link></div> : null;
  return { run, card };
}

export function FeedbackBar({ insightId, audience, type, entities = [], claim, fundId, snapshotId, cruxes = [], compact = false, sticky = false }: {
  insightId: string; audience: string; fundId?: string; snapshotId?: string | null; type?: string; entities?: string[]; claim?: string; cruxes?: string[]; compact?: boolean; sticky?: boolean;
}) {
  const act = useAction();
  const { readOnly: accountReadOnly, asOf } = useApp();
  const readOnly = accountReadOnly || Boolean(asOf);
  const [vote, setVote] = useState<1 | -1 | null>(null);
  const [muted, setMuted] = useState<string | null>(null);
  const [watched, setWatched] = useState(false);
  const dd = useDeepDive();

  const up = async () => { if (await act(() => sendFeedback(insightId, audience, 1), "Thanks — marked useful") !== undefined) setVote(1); };
  const down = async (reason: string) => { if (await act(() => sendFeedback(insightId, audience, -1, reason), "Feedback recorded") !== undefined) setVote(-1); };
  const mute = async (m: string) => { if (await act(() => sendMute(insightId, audience, m), `Muted ${m}`) !== undefined) setMuted(m); };
  const watch = async (text: string, kind: string) => { if (await act(() => createWatch(text, kind, insightId), "Added to Monitoring") !== undefined) setWatched(true); };
  const records = entities.slice(0, 5);

  return (
    <div className={sticky ? "actionbar no-print" : "stack"} style={sticky ? undefined : { gap: 6 }}>
      <div className="row" style={{ gap: 6 }}>
        <button type="button" onClick={up} aria-pressed={vote === 1} className={vote === 1 ? "on" : ""} disabled={readOnly} title="Useful (+)" aria-label="Useful"><ThumbsUp size={14} aria-hidden="true" />{!compact && " Useful"}</button>
        <Menu up={sticky} label={<><ThumbsDown size={14} aria-hidden="true" />{!compact && " Not useful"}<ChevronDown size={12} aria-hidden="true" /></>} title="Not useful (−)">
          {(close) => DOWN_REASONS.map(([k, l]) => <button key={k} role="menuitem" disabled={readOnly} onClick={() => { close(); down(k); }}>{l}</button>)}
        </Menu>
        {cruxes.length > 0 ? (
          <Menu up={sticky} label={<>{watched ? "Monitoring ✓" : "Monitor a question"} ▾</>}>
            {(close) => [...cruxes.map((c) => <button key={c} role="menuitem" disabled={readOnly} onClick={() => { close(); watch(c, "crux"); }}>◆ {c.length > 70 ? `${c.slice(0, 70)}…` : c}</button>),
              <button key="__all" role="menuitem" disabled={readOnly} onClick={() => { close(); watch(claim ?? insightId, "insight"); }}>Monitor this story</button>]}
          </Menu>
        ) : (
          <button type="button" className={watched ? "on" : ""} disabled={readOnly} onClick={() => watch(claim ?? insightId, "insight")} title="Monitor updates (w)">{watched ? "Monitoring ✓" : "Monitor updates"}</button>
        )}
        <ResearchAction selection={{ origin_type: "finding", origin_id: insightId, fund_id: fundId, snapshot_id: snapshotId }} />
        <button type="button" disabled={readOnly} onClick={() => dd.run({ insight_id: insightId })} title="Investigate further (d)">Create research memo</button>
        {!compact && (
          <Menu up={sticky} label={<>{muted ? `muted ${muted}` : "mute"} ▾</>}>
            {(close) => [
              ...(type ? [<button key="t" role="menuitem" disabled={readOnly} onClick={() => { close(); mute(`type:${type}`); }}>Mute type “{type}”</button>] : []),
              ...records.map((record) => <button key={record} role="menuitem" disabled={readOnly} onClick={() => { close(); mute(`entity:${record}`); }}>Mute record “{record}”</button>),
              <Link key="preferences" role="menuitem" to="/intel/preferences" onClick={close}>Manage followed and muted research →</Link>,
            ]}
          </Menu>
        )}
        {vote !== null && <span className="small muted">{vote === 1 ? "▲ voted useful" : "▼ voted not useful"}</span>}
        {readOnly && <span className="small muted">read-only</span>}
      </div>
      {dd.card}
    </div>
  );
}

export function takeOf(card: { take?: unknown }) { return obj(card.take); }
