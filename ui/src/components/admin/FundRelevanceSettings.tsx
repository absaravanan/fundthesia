import { useRef, useState } from "react";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
import { SelectField, SelectOption } from "../SelectField";
import { Loading } from "../ui";
import { shiftDecimal } from "../investments/decimal";
import type { MonitoringReferences } from "../investments/monitorTypes";
import type { FundRelevance } from "../investments/relevanceTypes";

export function FundRelevanceSettings() {
  const { configuration } = useApp();
  if (!configuration?.navigation.some(view => view.capability === "portfolio")) return null;
  return <FundSettings />;
}
function FundSettings() {
  const refs = useApi<MonitoringReferences>("/intel/investments/references");
  const [fund, setFund] = useState("");
  const policy = useApi<FundRelevance["policy"]>(fund ? `/intel/investments/relevance-policy?fund_id=${encodeURIComponent(fund)}` : null);
  return <section className="panel stack"><h2>Fund relevance rules</h2><p className="small muted">Versioned deterministic review thresholds for each fund. These rules prioritize research reviews and do not change a finding’s evidence status, predict returns, or authorize trades.</p><label>Fund<SelectField value={fund} onValueChange={setFund}><SelectOption value="">Choose fund</SelectOption>{refs.data?.funds.map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label>
    {refs.error && <p role="alert">{refs.error}</p>}{fund && (!policy.data ? <Loading error={policy.error} /> : <PolicyEditor key={`${fund}:${policy.data.id ?? "baseline"}`} fundId={fund} policy={policy.data} onSaved={policy.reload} />)}
  </section>;
}
function PolicyEditor({ fundId, policy, onSaved }: { fundId: string; policy: FundRelevance["policy"]; onSaved: () => void }) {
  const { me, isOperator, readOnly, asOf, toast } = useApp();
  const [weight, setWeight] = useState(shiftDecimal(policy.material_weight, 2));
  const [change, setChange] = useState(shiftDecimal(policy.significant_relative_change, 2));
  const [days, setDays] = useState(policy.urgent_days);
  const [rationale, setRationale] = useState("");
  const [preview, setPreview] = useState(false);
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false), key = useRef(crypto.randomUUID());
  const canWrite = isOperator && !readOnly && !asOf && me?.permissions?.includes("console:manage_knowledge");
  async function save() {
    if (lock.current || !canWrite) return;
    lock.current = true; setBusy(true); setFailure("");
    try { await api.post("/intel/investments/relevance-policy", { fund_id: fundId, material_weight: shiftDecimal(weight, -2), significant_relative_change: shiftDecimal(change, -2), urgent_days: days, rationale, previous_id: policy.id, idempotency_key: key.current }); toast("Fund relevance rule revision saved", "ok"); onSaved(); }
    catch (e) { setFailure(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  return <form className="stack" onChange={() => { setPreview(false); key.current = crypto.randomUUID(); }} onSubmit={e => { e.preventDefault(); if (preview) save(); else setPreview(true); }}><p className="small muted">Current basis: {policy.rationale}</p><fieldset className="stack border-0 p-0 m-0 min-w-0" disabled={busy || !canWrite}>
    <label>Material known holding weight (%)<input required value={weight} onChange={e => setWeight(e.target.value)} /></label><label>Significant absolute relative expectation change (%)<input required value={change} onChange={e => setChange(e.target.value)} /></label><label>Near-term catalyst horizon (days)<input required type="number" min={1} max={365} value={days} onChange={e => setDays(Number(e.target.value))} /></label><label>Reason for this rule revision<textarea required minLength={20} maxLength={5000} value={rationale} onChange={e => setRationale(e.target.value)} /></label>
    {preview && <section className="card small"><h3>Review rule change</h3><p>Material weight: {shiftDecimal(policy.material_weight, 2)}% → {weight}%</p><p>Significant expectation change: {shiftDecimal(policy.significant_relative_change, 2)}% → {change}%</p><p>Catalyst horizon: {policy.urgent_days} → {days} days</p><p>{rationale}</p><p className="muted">Saving changes future fund review calculations. Frozen analyses and earlier rule revisions remain unchanged. Validate thresholds against pilot labels before making performance claims.</p></section>}
    {failure && <p role="alert" className="error-box">{failure}</p>}<button disabled={busy || !canWrite}>{busy ? "Saving…" : preview ? "Save shared rule revision" : "Preview rule change"}</button>
  </fieldset></form>;
}
