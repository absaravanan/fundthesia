import { day } from "../../format";
import { CitedText } from "./CitationChip";

const STATUS_ICON: Record<string, string> = { open: "○", confirmed: "✓", refuted: "✕", expired: "⌛" };

export function StatusTag({ status }: { status?: string | null }) {
  if (!status) return null;
  const cls = status === "confirmed" ? "ok" : status === "refuted" ? "bad" : status === "expired" ? "" : "warn";
  return <span className={`badge ${cls}`}>{STATUS_ICON[status] ?? "·"} {status}</span>;
}

/** Crux text, watch toggle, status, due date. */
export function CruxRow({ text, watched, onToggle, status, due, busy }: {
  text: string; watched?: boolean; onToggle?: () => void; status?: string | null; due?: string | null; busy?: boolean;
}) {
  return (
    <div className="crux">
      <span aria-hidden style={{ color: "var(--ai)" }}>◆</span>
      <span className="grow"><CitedText text={text} /></span>
      <StatusTag status={status} />
      {due && <span className="small muted">due {day(due)}</span>}
      {onToggle && (
        <button type="button" className={watched ? "on" : ""} aria-pressed={Boolean(watched)} disabled={busy} onClick={onToggle}>
          {watched ? "Monitoring ✓" : "Monitor updates"}
        </button>
      )}
    </div>
  );
}
