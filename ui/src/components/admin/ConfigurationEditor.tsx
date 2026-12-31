import { SelectField, SelectOption } from "../SelectField";
import { Link } from "react-router";
import { LineListInput } from "../ui/LineListInput";
import { obj, str } from "../../format";

/** Common edits preserve unknown configuration fields; raw JSON remains available for advanced changes. */
export function ConfigurationEditor({ kind, value, onChange, readOnly }: { kind: string; value: string; onChange: (value: string) => void; readOnly: boolean }) {
  let body: Record<string, unknown> | null = null;
  try { const parsed = JSON.parse(value); if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) body = parsed; } catch { /* keep the advanced editor available for repair */ }
  const front = obj(body?.front);
  const update = (key: string, next: unknown, nested = false) => {
    if (!body) return;
    onChange(JSON.stringify(nested ? { ...body, front: { ...front, [key]: next } } : { ...body, [key]: next }, null, 2));
  };
  return <div className="configuration-fields">
    {body && <fieldset disabled={readOnly} className="configuration-fields">
      {["agent", "prompt", "skill"].includes(kind) && <label>Instructions<textarea value={str(body.text)} onChange={(event) => update("text", event.target.value)} /></label>}
      {kind === "agent" && <>
        <label>Model profile<input value={str(front.model_role)} onChange={(event) => update("model_role", event.target.value, true)} /></label>
        <label>Spending limit per run (USD)<input type="number" min="0" step="0.01" value={front.budget_usd == null ? "" : Number(front.budget_usd)} onChange={(event) => update("budget_usd", event.target.value === "" ? undefined : Number(event.target.value), true)} /></label>
        <label>Maximum tool rounds<input type="number" min="0" step="1" value={front.max_tool_rounds == null ? "" : Number(front.max_tool_rounds)} onChange={(event) => update("max_tool_rounds", event.target.value === "" ? undefined : Number(event.target.value), true)} /></label>
        <label>Tools (one identifier per line)<LineListInput value={Array.isArray(front.tools) ? front.tools as string[] : []} onChange={(tools) => update("tools", tools, true)} /></label>
        <label>MCP categories (one per line)<LineListInput value={Array.isArray(front.mcp) ? front.mcp as string[] : []} onChange={(categories) => update("mcp", categories, true)} /></label>
        <p className="small muted">Use the categories configured on <Link to="/admin/mcp">MCP servers</Link>. Saving a draft does not grant access until it is activated.</p>
        <label>Permission level<SelectField aria-label="Permission level" value={str(front.trust_tier)} onValueChange={selectedValue => update("trust_tier", selectedValue, true)}>{["reader", "analyst", "writer", "operator"].map((tier) => <SelectOption key={tier} value={tier}>{tier}</SelectOption>)}</SelectField></label>
        <p className="small muted">Permission level: {str(front.trust_tier) || "Not specified"}. Tool and permission changes must pass configuration checks before activation.</p>
      </>}
      {kind === "model_profile" && <>
        <label>Model identifier<input value={str(body.model)} onChange={(event) => update("model", event.target.value)} /></label>
        <label>Fallback models (one identifier per line)<LineListInput value={Array.isArray(body.fallback_models) ? body.fallback_models as string[] : []} onChange={(models) => update("fallback_models", models)} /></label>
        <label>Maximum output tokens<input type="number" min="1" step="1" value={body.max_output_tokens == null ? "" : Number(body.max_output_tokens)} onChange={(event) => update("max_output_tokens", event.target.value === "" ? undefined : Number(event.target.value))} /></label>
      </>}
    </fieldset>}
    <details open={!body}><summary>Advanced configuration JSON</summary><label className="small muted" htmlFor="config-body">Configuration</label><textarea id="config-body" className="mono min-h-80" value={value} readOnly={readOnly} onChange={(event) => onChange(event.target.value)} /></details>
  </div>;
}
