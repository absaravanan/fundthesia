import { SelectField, SelectOption } from "../../components/SelectField";
import { useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../../api";
import { Empty, Loading, PageHead } from "../../components/ui";
import { useApp } from "../../context";
import { arr, dt, str } from "../../format";
import { useAction, useApi } from "../../hooks";

interface Supp { id: string; unit?: string; unit_kind?: string; unit_id?: string; step?: string; rule?: string; reason?: string; audience?: string; rescued_by?: string | null; at?: string; detail?: unknown }

const STAGES = ["normalise", "prefilter", "triage", "gate", "near_duplicate", "dedupe", "cap", "coalesced", "extract", "verify", "muted", "route"];

export default function Filtered() {
  const [params, setParams] = useSearchParams();
  const step = params.get("step") ?? "";
  const rule = params.get("rule") ?? "";
  const qs = new URLSearchParams();
  if (step) qs.set("step", step);
  if (rule) qs.set("rule", rule);
  const { data, error, reload } = useApi<Supp[]>(`/system/quality/filtered${qs.toString() ? `?${qs}` : ""}`);
  const { readOnly } = useApp();
  const act = useAction();
  const pending = useRef(new Set<string>());
  const [rescuing, setRescuing] = useState<string[]>([]);
  const setP = (k: string, v: string) => setParams((p) => { const n = new URLSearchParams(p); if (v) n.set(k, v); else n.delete(k); return n; });
  const rows = arr<Supp>(data);
  const steps = useMemo(() => Array.from(new Set([...STAGES, ...rows.map((r) => r.step ?? "")].filter(Boolean))), [rows]);
  const rules = useMemo(() => Array.from(new Set([rule, ...rows.map((r) => r.rule ?? "")].filter(Boolean))).sort(), [rows, rule]);
  const rescue = async (s: Supp) => {
    if (pending.current.has(s.id)) return;
    pending.current.add(s.id); setRescuing([...pending.current]);
    try { if (await act(() => api.post(`/system/quality/filtered/${encodeURIComponent(s.id)}/rescue`), "Exclusion flagged for review") !== undefined) reload(); }
    finally { pending.current.delete(s.id); setRescuing([...pending.current]); }
  };
  return (
    <div>
      <PageHead title="Excluded items" sub="Items excluded from research, with their reasons. Flag an exclusion for review to record a quality label; this does not restore or reprocess the item." />
      <div className="filters">
        <span className="label">stage</span>
        <SelectField value={step} onValueChange={selectedValue => setP("step", selectedValue)} aria-label="Stage"><SelectOption value="">all stages</SelectOption>{steps.map((s) => <SelectOption key={s}>{s}</SelectOption>)}</SelectField>
        <span className="label">rule</span>
        <SelectField value={rule} onValueChange={selectedValue => setP("rule", selectedValue)} aria-label="Rule"><SelectOption value="">all rules</SelectOption>{rules.map((r) => <SelectOption key={r}>{r}</SelectOption>)}</SelectField>
        {data && <span className="small muted">{rows.length} excluded</span>}
      </div>
      {!data ? <Loading error={error} /> : rows.length === 0 ? <Empty>No excluded items{step ? ` at ${step}` : ""}.</Empty> : (
        <section className="panel table-wrap">
          <table>
            <thead><tr><th>When</th><th>Unit</th><th>Stage</th><th>Rule</th><th>Reason</th><th>Audience</th><th /></tr></thead>
            <tbody>{rows.map((s) => (
              <tr key={s.id}>
                <td className="num muted small">{dt(s.at)}</td>
                <td className="small">{s.unit_kind && <span className="badge">{s.unit_kind}</span>} {(s.unit_kind === "insight" || s.unit?.startsWith("insight:")) ? <Link to={`/intel/insight/${encodeURIComponent(s.unit_id ?? s.unit!.slice("insight:".length))}`}>{s.unit}</Link> : <span className="mono">{s.unit}</span>}
                  {s.detail != null && str(s.detail) !== "{}" && <details><summary>detail</summary><pre className="small" style={{ whiteSpace: "pre-wrap", margin: 0 }}>{JSON.stringify(s.detail, null, 2)}</pre></details>}</td>
                <td><button className="ghost" onClick={() => setP("step", s.step ?? "")}><span className="badge">{s.step}</span></button></td>
                <td><button className="ghost" onClick={() => setP("rule", s.rule ?? "")}><code>{s.rule ?? "–"}</code></button></td>
                <td className="small">{s.reason}</td>
                <td className="small">{s.audience ?? "–"}</td>
                <td>{s.rescued_by ? <span className="badge ok">✓ flagged by {s.rescued_by}</span> : <button disabled={readOnly || rescuing.includes(s.id)} onClick={() => rescue(s)}>{rescuing.includes(s.id) ? "Recording…" : "Flag for review"}</button>}</td>
              </tr>
            ))}</tbody>
          </table>
        </section>
      )}
    </div>
  );
}
