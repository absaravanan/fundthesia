import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";

interface Job<T> {
  task_id: string; status: string; error: string | null; clock: { as_of: string };
  steps: { step: string; status: string; error: string | null }[];
  preview: (T & { selection: Record<string, unknown> }) | null;
  can_restart_interrupted?: boolean; can_finalize_cancellation?: boolean;
}
const labels: Record<string, string> = { freeze_inputs: "Check selected inputs", compute: "Calculate", verify: "Verify calculation", check_constraints: "Check fund constraints", freeze_review_inputs: "Check selected research and actions" };
const canonical = (value: unknown): string => JSON.stringify(value, (_, item) => {
  if (typeof item === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(item) && Number.isFinite(Date.parse(item))) {
    const fraction = (item.match(/\.(\d+)/)?.[1] ?? "").replace(/0+$/, "");
    return `${new Date(item).toISOString().slice(0, 19)}${fraction ? `.${fraction}` : ""}Z`;
  }
  return item && typeof item === "object" && !Array.isArray(item) ? Object.fromEntries(Object.entries(item).sort(([a], [b]) => a.localeCompare(b))) : item;
});

export function QueuedPreview<T>({ kind, selection, disabled, onReady, onRestore, onUnavailable }: {
  kind: "valuation" | "scenarios" | "reports"; selection: Record<string, unknown> | null; disabled?: boolean;
  onReady: (preview: T, body: Record<string, unknown>) => void;
  onRestore?: (selection: Record<string, unknown>) => void | boolean;
  onUnavailable?: () => void;
}) {
  const { readOnly, asOf, me } = useApp();
  const canManage = !readOnly && !asOf && ["analyst", "operator", "admin"].includes(me?.role ?? "");
  const [params, setParams] = useSearchParams(), key = `${kind}_preview_task`;
  const taskId = params.get(key);
  const [job, setJob] = useState<Job<T> | null>(null), [error, setError] = useState(""), [busy, setBusy] = useState(false), [retry, setRetry] = useState(0);
  const lock = useRef(false), delivered = useRef("");
  const callbacks = useRef({ selection, onReady, onUnavailable });
  useEffect(() => { callbacks.current = { selection, onReady, onUnavailable }; });
  useEffect(() => {
    if (!taskId) { setJob(null); return; }
    let active = true, timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const value = await api.get<Job<T>>(`/intel/investments/workflow-previews/tasks/${encodeURIComponent(taskId!)}`);
        if (!active) return;
        setJob(value); setError("");
        if (["queued", "running", "cancel_requested"].includes(value.status)) timer = setTimeout(() => void poll(), 1200);
        if (value.preview && delivered.current !== value.task_id) {
          const matches = callbacks.current.selection !== null && Object.entries(callbacks.current.selection).every(([field, expected]) => canonical(value.preview!.selection[field]) === canonical(expected));
          if (matches) {
            delivered.current = value.task_id;
            callbacks.current.onReady(value.preview, { ...value.preview.selection, knowledge_cutoff: value.preview.selection.knowledge_cutoff ?? value.clock.as_of, idempotency_key: crypto.randomUUID() });
          } else setError("This completed preview uses a different selection. Restore those inputs or start a new preview.");
        }
      } catch (e) {
        if (active) { setJob(null); delivered.current = ""; callbacks.current.onUnavailable?.(); setError(friendly(e)); }
      }
    }
    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, [taskId, retry]);
  async function launch() {
    if (lock.current || !selection) return;
    lock.current = true; setBusy(true); setError("");
    try {
      const value = await api.post<{ task_id: string }>(`/intel/investments/workflow-previews/${kind}`, selection);
      setJob(null);
      setParams(previous => { const next = new URLSearchParams(previous); next.set(key, value.task_id); return next; });
    } catch (e) { setError(friendly(e)); }
    finally { lock.current = false; setBusy(false); }
  }
  async function recover(action: "restart-interrupted" | "finalize-cancellation") {
    if (lock.current || !taskId || !canManage) return;
    lock.current = true; setBusy(true); setError("");
    try {
      const value = await api.post<{ task_id: string }>(`/intel/investments/workflow-previews/tasks/${encodeURIComponent(taskId)}/${action}`);
      delivered.current = ""; callbacks.current.onUnavailable?.(); setJob(null);
      setParams(previous => { const next = new URLSearchParams(previous); next.set(key, value.task_id); return next; });
      setRetry(value => value + 1);
    } catch (e) { setError(friendly(e)); }
    finally { lock.current = false; setBusy(false); }
  }
  const running = !!taskId && (!job || ["queued", "running", "cancel_requested"].includes(job.status));
  return <div className="stack"><div className="row"><button type="button" disabled={disabled || !selection || busy || running} onClick={() => void launch()}>Run background preview</button>{running && <button type="button" disabled={busy} onClick={() => { setBusy(true); void api.post(`/intel/investments/workflow-previews/tasks/${encodeURIComponent(taskId!)}/cancel`).then(() => setRetry(value => value + 1)).catch(e => setError(friendly(e))).finally(() => setBusy(false)); }}>Cancel background preview</button>}</div>
    {taskId && <details open><summary>Background preview · {job?.status ?? "loading"}</summary><p className="small muted">Inputs are fixed when queued. Completion checks calculation consistency; human review and saving remain separate.</p>{job?.steps.map(row => <p className="small" key={row.step}>{labels[row.step] ?? row.step}: {row.status}{row.error ? ` · ${row.error}` : ""}</p>)}{job?.error && <p className="error" role="alert">{job.error}</p>}<button type="button" onClick={() => setRetry(value => value + 1)}>Refresh preview status</button><button type="button" onClick={() => setParams(previous => { const next = new URLSearchParams(previous); next.delete(key); return next; })}>Dismiss preview status</button></details>}
    {job?.can_restart_interrupted && <div className="stack"><p className="small muted">Restart checks the retained selection at its original cutoff. The previous preview remains in history; saving requires human review.</p><button type="button" disabled={busy || !canManage} onClick={() => void recover("restart-interrupted")}>Restart interrupted preview</button></div>}
    {job?.can_finalize_cancellation && <button type="button" disabled={busy || !canManage} onClick={() => void recover("finalize-cancellation")}>Finish interrupted cancellation</button>}
    {job?.preview && onRestore && <button type="button" disabled={busy} onClick={() => { if (onRestore(job.preview!.selection) !== false) { delivered.current = ""; setRetry(value => value + 1); } }}>Restore queued report selection</button>}
    {error && <p className="error" role="alert">{error}</p>}</div>;
}
