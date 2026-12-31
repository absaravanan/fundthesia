import { TableRegion } from "../ui";

export interface DCFCase {
  name: "bear" | "base" | "bull";
  cash_flows: { payment_date: string; amount: string | null }[];
  discount_rate: string | null; terminal_growth: string | null; terminal_cash_flow: string | null;
  net_debt: string | null; nonoperating_assets: string | null; minority_interest: string | null;
  preferred_equity: string | null; other_claims: string | null; diluted_shares: string | null;
  rationale: string; weight: string | null;
}
export interface DCFDefinition {
  template: "equity_fcff_dcf/v1"; currency: string; cash_flow_basis: "fcff_after_tax_unlevered";
  discounting: "end_period_actual_365"; valuation_date: string; share_basis: string; bridge_rationale: string; terminal_rationale: string;
  cases: DCFCase[]; weights_rationale: string | null; evidence_ids: string[];
  assumption_links: { published_assumption_id: string; case: string; field: string; rationale: string }[];
  sensitivity_discount_rates: string[]; sensitivity_growth_rates: string[]; sensitivity_shares: string[]; sample: boolean;
}
interface DCFComputedCase {
  name: string; enterprise_value: string; residual_equity_value: string; value_per_share: string | null;
  valuation_gap_to_price: string | null; present_cash_flows: string; present_terminal_value: string;
  terminal_value_at_horizon: string; terminal_next_cash_flow: string; terminal_fraction_of_enterprise: string | null;
  cash_flow_schedule: { payment_date: string; amount: string; years: string; discount_factor: string; present_value: string }[];
}
export interface DCFResult {
  template: "equity_fcff_dcf/v1"; status: string; missing_inputs: string[]; method: string; limitations: string[];
  currency: string; valuation_date: string; cases: DCFComputedCase[]; weighted_value_per_share: string | null;
  sensitivity: { field: string; input: string; status: string; reason?: string; value_per_share: string | null; value_change_from_base: string | null }[];
  comparison_to_previous_model?: { status: string; explanation: string; changed_inputs: { case: string; field: string; before: unknown; after: unknown }[]; cases: { name: string; before_value_per_share: string | null; after_value_per_share: string | null; value_change: string | null }[] };
}
type CaseField = Exclude<keyof DCFCase, "name" | "cash_flows" | "rationale" | "weight">;
export const dcfFields: [CaseField | "cash_flows", string][] = [
  ["cash_flows", "Dated FCFF schedule"], ["discount_rate", "WACC (fraction)"], ["terminal_growth", "Terminal growth (fraction)"],
  ["terminal_cash_flow", "Normalized annual terminal FCFF"], ["net_debt", "Net debt (negative for net cash)"],
  ["nonoperating_assets", "Other nonoperating assets"], ["minority_interest", "Minority interest"],
  ["preferred_equity", "Preferred equity"], ["other_claims", "Other senior claims"], ["diluted_shares", "Diluted common shares"],
];
export function blankDCF(): DCFDefinition {
  return { template: "equity_fcff_dcf/v1", currency: "", cash_flow_basis: "fcff_after_tax_unlevered", discounting: "end_period_actual_365", valuation_date: "", share_basis: "", bridge_rationale: "", terminal_rationale: "", cases: (["bear", "base", "bull"] as const).map(name => ({ name, cash_flows: [{ payment_date: "", amount: null }], discount_rate: null, terminal_growth: null, terminal_cash_flow: null, net_debt: null, nonoperating_assets: null, minority_interest: null, preferred_equity: null, other_claims: null, diluted_shares: null, rationale: "", weight: null })), weights_rationale: null, evidence_ids: [], assumption_links: [], sensitivity_discount_rates: [], sensitivity_growth_rates: [], sensitivity_shares: [], sample: false };
}

export function DCFEditor({ definition: d, onChange }: { definition: DCFDefinition; onChange: (definition: DCFDefinition) => void }) {
  function changeCase(index: number, changes: Partial<DCFCase>) { onChange({ ...d, cases: d.cases.map((row, i) => i === index ? { ...row, ...changes } : row) }); }
  function changeDate(index: number, date: string) { onChange({ ...d, cases: d.cases.map(row => ({ ...row, cash_flows: row.cash_flows.map((flow, i) => i === index ? { ...flow, payment_date: date } : flow) })) }); }
  return <div className="stack">
    <p className="small muted">After-tax unlevered free cash flow to the firm, discounted at a constant WACC. Payment dates use end-period Actual/365. Enter annual FCFF after reinvestment and before interest or debt repayments; FCFE is a different basis.</p>
    <div className="row"><label>DCF currency<input required pattern="[A-Z]{3}" maxLength={3} value={d.currency} onChange={event => onChange({ ...d, currency: event.target.value.toUpperCase() })} /></label><label>DCF valuation date<input type="date" required value={d.valuation_date} onChange={event => onChange({ ...d, valuation_date: event.target.value })} /></label></div>
    <p className="small muted">The run cutoff must fall on this valuation date. Dates after the valuation date must be increasing, annual and within ten years. The first cash flow can be a stub period; enter its explicit amount without automatic scaling.</p>
    <label>DCF diluted share basis and anticipated dilution<textarea required minLength={20} value={d.share_basis} onChange={event => onChange({ ...d, share_basis: event.target.value })} /></label>
    <label>Enterprise-to-equity bridge rationale<textarea required minLength={20} value={d.bridge_rationale} onChange={event => onChange({ ...d, bridge_rationale: event.target.value })} /></label>
    <label>Terminal normalization and growth rationale<textarea required minLength={20} value={d.terminal_rationale} onChange={event => onChange({ ...d, terminal_rationale: event.target.value })} /></label>
    <details open><summary>Annual FCFF payment schedule (all cases)</summary>{d.cases[0].cash_flows.map((flow, index) => <div className="row" key={index}><label>Payment date {index + 1}<input type="date" required value={flow.payment_date} onChange={event => changeDate(index, event.target.value)} /></label><button type="button" disabled={d.cases[0].cash_flows.length === 1} onClick={() => onChange({ ...d, cases: d.cases.map(row => ({ ...row, cash_flows: row.cash_flows.filter((_, i) => i !== index) })) })}>Remove payment date {index + 1}</button></div>)}<button type="button" disabled={d.cases[0].cash_flows.length >= 10} onClick={() => onChange({ ...d, cases: d.cases.map(row => ({ ...row, cash_flows: [...row.cash_flows, { payment_date: "", amount: null }] })) })}>Add annual cash flow</button></details>
    <p className="small muted">Amounts are unscaled in the DCF currency. Explicit zero is required for absent bridge items. Net debt includes debt less cash; other nonoperating assets must exclude that cash. Normalized terminal FCFF is an annual amount at the final forecast date; the terminal formula grows it once.</p>
    {d.cases.map((row, index) => <fieldset className="panel stack" key={row.name}><legend>{row.name} · analyst DCF case</legend>
      {row.cash_flows.map((flow, i) => <label key={i}>FCFF on {flow.payment_date || `payment ${i + 1}`}<input inputMode="decimal" value={flow.amount ?? ""} onChange={event => changeCase(index, { cash_flows: row.cash_flows.map((item, j) => j === i ? { ...item, amount: event.target.value || null } : item) })} /></label>)}
      <div className="row">{dcfFields.filter(([field]) => field !== "cash_flows").map(([field, label]) => <label key={field}>{label}<input inputMode="decimal" value={row[field as CaseField] ?? ""} onChange={event => changeCase(index, { [field]: event.target.value || null })} /></label>)}</div>
      <label>DCF case rationale<textarea required minLength={20} value={row.rationale} onChange={event => changeCase(index, { rationale: event.target.value })} /></label>
      <label>Optional DCF analyst weight (fraction)<input inputMode="decimal" value={row.weight ?? ""} onChange={event => changeCase(index, { weight: event.target.value || null })} /></label>
    </fieldset>)}
    <details><summary>Isolated DCF sensitivity values</summary>{([["sensitivity_discount_rates", "WACC fractions"], ["sensitivity_growth_rates", "Terminal growth fractions"], ["sensitivity_shares", "Diluted share counts"]] as const).map(([key, label]) => <label key={key}>{label} (comma separated, at most nine)<input defaultValue={d[key].join(",")} onBlur={event => onChange({ ...d, [key]: event.target.value.split(",").map(value => value.trim()).filter(Boolean) })} /></label>)}</details>
  </div>;
}
const pct = (value: string | null) => value === null ? "Unavailable" : `${(Number(value) * 100).toFixed(2)}%`;
const show = (value: unknown) => value === null ? "Missing" : typeof value === "string" ? value : JSON.stringify(value);
export function DCFResults({ result: r }: { result: DCFResult }) {
  return <div className="stack"><strong>DCF state: {r.status}</strong><p className="small">Valuation date: {r.valuation_date} · {r.currency}</p>{r.missing_inputs.length > 0 && <ul>{r.missing_inputs.map(item => <li key={item}>{item}</li>)}</ul>}<p className="small muted">{r.method}</p>
    {r.cases.length > 0 && <TableRegion label="DCF valuation cases table"><table><thead><tr><th>Analyst case</th><th>Operating enterprise value</th><th>Residual equity value</th><th>Present value / diluted share</th><th>Gap to current price</th></tr></thead><tbody>{r.cases.map(row => <tr key={row.name}><td>{row.name}</td><td>{row.enterprise_value}</td><td>{row.residual_equity_value}</td><td>{row.value_per_share ?? "Unavailable: nonpositive residual"}</td><td>{pct(row.valuation_gap_to_price)}</td></tr>)}</tbody></table></TableRegion>}
    {r.weighted_value_per_share !== null && <p>Analyst-weighted present value per share: {r.weighted_value_per_share} {r.currency}. These weights are judgments.</p>}
    {r.cases.map(row => <details key={row.name}><summary>{row.name}: discounted cash flows and terminal value</summary><TableRegion label="DCF cash flow schedule table"><table><thead><tr><th>Payment date</th><th>FCFF</th><th>Actual/365 years</th><th>Discount divisor</th><th>Present value</th></tr></thead><tbody>{row.cash_flow_schedule.map(flow => <tr key={flow.payment_date}><td>{flow.payment_date}</td><td>{flow.amount}</td><td>{flow.years}</td><td>{flow.discount_factor}</td><td>{flow.present_value}</td></tr>)}</tbody></table></TableRegion><p className="small">PV of forecast cash flows: {row.present_cash_flows}. Normalized next annual terminal FCFF: {row.terminal_next_cash_flow}. Terminal value at horizon: {row.terminal_value_at_horizon}. Present terminal value: {row.present_terminal_value}. Terminal fraction of enterprise value: {pct(row.terminal_fraction_of_enterprise)}.</p></details>)}
    {r.sensitivity.length > 0 && <details><summary>Isolated DCF sensitivity to base-case inputs</summary><TableRegion label="DCF sensitivities table"><table><thead><tr><th>Changed input</th><th>Value</th><th>Present value / share</th><th>Change from base</th></tr></thead><tbody>{r.sensitivity.map((row, i) => <tr key={i}><td>{row.field}</td><td>{row.input}</td><td>{row.status === "invalid" ? row.reason : row.value_per_share ?? "Unavailable"}</td><td>{row.value_change_from_base ?? "Unavailable"}</td></tr>)}</tbody></table></TableRegion><p className="small muted">Each row changes one base-case input. Invalid terminal spreads produce no valuation.</p></details>}
    {r.comparison_to_previous_model && <details><summary>DCF changes from previous revision</summary><p className="small">{r.comparison_to_previous_model.explanation}</p><TableRegion label="DCF model input changes table"><table><thead><tr><th>Case</th><th>Input</th><th>Before</th><th>After</th></tr></thead><tbody>{r.comparison_to_previous_model.changed_inputs.map((row, i) => <tr key={i}><td>{row.case}</td><td>{row.field}</td><td>{show(row.before)}</td><td>{show(row.after)}</td></tr>)}</tbody></table></TableRegion><TableRegion label="DCF comparison table"><table><thead><tr><th>Case</th><th>Previous value / share</th><th>Revised value / share</th><th>Change</th></tr></thead><tbody>{r.comparison_to_previous_model.cases.map(row => <tr key={row.name}><td>{row.name}</td><td>{row.before_value_per_share ?? "Unavailable"}</td><td>{row.after_value_per_share ?? "Unavailable"}</td><td>{row.value_change ?? "Unavailable"}</td></tr>)}</tbody></table></TableRegion></details>}
    <ul className="small muted">{r.limitations.map(item => <li key={item}>{item}</li>)}</ul>
  </div>;
}
