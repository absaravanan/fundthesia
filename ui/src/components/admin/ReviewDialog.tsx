import { useId, useRef, useState, type ReactNode } from "react";
import { friendly } from "../../api";
import { useModalFocus } from "../../hooks";
import { Button } from "../ui/button";

/** In-page review works in embedded browsers where native prompts may be suppressed. */
export function ReviewDialog({ title, confirm, requiredReason = false, children, onConfirm, onClose }: {
  title: string; confirm: string; requiredReason?: boolean; children?: ReactNode;
  onConfirm: (data: FormData) => Promise<void>; onClose: () => void;
}) {
  const ref = useRef<HTMLFormElement>(null), sending = useRef(false);
  const [busy, setBusy] = useState(false), [error, setError] = useState("");
  const titleId = useId(), reasonId = useId();
  const close = () => { if (!sending.current) onClose(); };
  useModalFocus(ref, true, close);
  return <div className="fixed inset-0 z-[70] flex items-center justify-center p-4" data-modal-open>
    <div className="absolute inset-0" style={{ background: "var(--overlay)" }} onClick={close} aria-hidden="true" />
    <form ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} className="panel stack relative w-full max-w-xl max-h-[85dvh] overflow-y-auto" onSubmit={async (event) => {
      event.preventDefault(); if (sending.current) return;
      const data = new FormData(event.currentTarget);
      sending.current = true; setBusy(true); setError("");
      try { await onConfirm(data); } catch (error) { setError(friendly(error)); }
      finally { sending.current = false; setBusy(false); }
    }}>
      <h2 id={titleId} className="text-lg font-semibold">{title}</h2>
      {children}
      <label htmlFor={reasonId} className="small">{requiredReason ? "Reason" : "Rationale (optional)"}</label>
      <textarea id={reasonId} name="rationale" required={requiredReason} disabled={busy} maxLength={2000} />
      {error && <div className="error-box" role="alert">{error}</div>}
      <div className="row"><Button type="submit" disabled={busy}>{busy ? "Saving…" : confirm}</Button><Button variant="outline" type="button" disabled={busy} onClick={close}>Cancel</Button></div>
    </form>
  </div>;
}
