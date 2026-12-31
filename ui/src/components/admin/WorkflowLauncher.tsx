import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
import { Button } from "../ui/button";
import { Loading } from "../ui";
interface Choice { pack: string; key: string; name: string }
export function WorkflowLauncher() {
  const { readOnly, asOf, isOperator, toast } = useApp();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const options = useApi<Choice[]>(open ? "/system/runs/launch-options" : null);
  const [choice, setChoice] = useState("");
  const [inputs, setInputs] = useState("{}");
  const [busy, setBusy] = useState(false);
  const locked = readOnly || Boolean(asOf) || !isOperator;
  return <section className="management-panel"><div className="row"><Button disabled={locked} onClick={() => setOpen(!open)}>Run workflow</Button><Link to="/admin/workflows">Create or configure workflows →</Link></div>
    {locked && <p className="permission-notice">Starting a workflow requires Operator or Admin access in a live, writable workspace. Past runs retain their execution history.</p>}
    {open && <div className="management-body">{!options.data ? <Loading error={options.error} /> : <form className="configuration-fields" onSubmit={async (event) => { event.preventDefault(); if (busy || locked) return; const selected = options.data?.find((item) => `${item.pack}/${item.key}` === choice); if (!selected) return; let params: unknown; try { params = JSON.parse(inputs); if (!params || typeof params !== "object" || Array.isArray(params)) throw new Error(); } catch { toast("Workflow inputs must be a JSON object", "error"); return; } setBusy(true); try { const result = await api.post<{ run_id: string }>(`/system/runs/presets/${encodeURIComponent(selected.pack)}/${encodeURIComponent(selected.key)}`, { params }); navigate(`/admin/runs/${encodeURIComponent(result.run_id)}`); toast("Workflow queued", "ok"); } catch (exception) { toast(friendly(exception), "error"); } finally { setBusy(false); } }}>
      <fieldset disabled={locked || busy} className="configuration-fields"><label>Active workflow<select required value={choice} onChange={(event) => setChoice(event.target.value)}><option value="">Choose a workflow…</option>{options.data.map((item) => <option key={`${item.pack}/${item.key}`} value={`${item.pack}/${item.key}`}>{item.name} ({item.pack})</option>)}</select></label>{!options.data.length && <p>No active workflows. Create and activate one in Research configuration.</p>}<label>Inputs (JSON)<textarea rows={4} className="mono" value={inputs} onChange={(event) => setInputs(event.target.value)} /></label><p className="small muted">Running uses this workflow’s configured sources, tools and publishing behavior, within workspace budgets.</p><div className="row"><Button type="submit" disabled={!choice}>{busy ? "Queueing…" : "Start workflow"}</Button><Button type="button" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button></div></fieldset>
    </form>}</div>}
  </section>;
}
