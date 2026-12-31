import { SelectField, SelectOption } from "../components/SelectField";
import { useRef, useState } from "react";
import { api, friendly } from "../api";
import { Button } from "../components/ui/button";
import { useApp } from "../context";

export default function WorkspaceDelivery({ workspaceId, revision, audiences }: { workspaceId: string; revision: number; audiences: { id: string; name: string }[] }) {
  const { workspaceChange } = useApp();
  const [audience, setAudience] = useState(audiences[0]?.id ?? "");
  const [email, setEmail] = useState(""), [slack, setSlack] = useState(""), [url, setUrl] = useState(""), [secret, setSecret] = useState("");
  const [clear, setClear] = useState(false), [working, setBusy] = useState(false), [error, setError] = useState(""), [notice, setNotice] = useState("");
  const busy = working || Boolean(workspaceChange);
  const pending = useRef(false);
  const base = `/workspaces/${workspaceId}/catalog/delivery/${encodeURIComponent(audience)}`;
  async function perform(fn: () => Promise<void>) {
    if (pending.current) return;
    pending.current = true; setBusy(true); setError(""); setNotice("");
    try { await fn(); } catch (e) { setError(friendly(e)); } finally { pending.current = false; setBusy(false); }
  }
  function reset() { setEmail(""); setSlack(""); setUrl(""); setSecret(""); setClear(false); setNotice(""); setError(""); }
  return <section className="panel stack gap-3"><h2>Notification channels</h2><p className="small muted">Configure destinations for published workspace insights. Credentials are encrypted and never returned. Saving sends no messages. Leave a field blank to keep its current value.</p>
    {error && <p className="error-box" role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    <fieldset disabled={busy} className="stack gap-3"><label>Research focus<SelectField aria-label="Research focus" value={audience} onValueChange={selectedValue => { reset(); setAudience(selectedValue); }}>{audiences.map((a) => <SelectOption key={a.id} value={a.id}>{a.name}</SelectOption>)}</SelectField></label>
      <Button variant="outline" onClick={() => perform(async () => { const state = await api.get<{ configured: string[] }>(base); setNotice(state.configured.length ? `Configured fields: ${state.configured.join(", ")}. Values are hidden.` : "No workspace delivery destinations configured."); })}>Check configured destinations</Button>
      <label>Email delivery URLs, one per line<textarea autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} rows={2} /></label>
      <label>Slack delivery URLs, one per line<textarea autoComplete="off" value={slack} onChange={(e) => setSlack(e.target.value)} rows={2} /></label>
      <label>Webhook URL<input autoComplete="off" type="url" value={url} onChange={(e) => setUrl(e.target.value)} /></label>
      <label>Webhook signing secret<input autoComplete="new-password" type="password" value={secret} onChange={(e) => setSecret(e.target.value)} /></label>
      <label className="row"><input type="checkbox" checked={clear} onChange={(e) => setClear(e.target.checked)} />Clear all destinations for this audience</label>
      <Button disabled={!audience || (!clear && !email.trim() && !slack.trim() && !url.trim() && !secret.trim())} onClick={() => perform(async () => {
        const values = clear ? { email: [], slack: [], webhook_url: "", webhook_secret: "" } : {
          ...(email.trim() ? { email: email.split("\n").map((s) => s.trim()).filter(Boolean) } : {}),
          ...(slack.trim() ? { slack: slack.split("\n").map((s) => s.trim()).filter(Boolean) } : {}),
          ...(url.trim() ? { webhook_url: url.trim() } : {}), ...(secret.trim() ? { webhook_secret: secret.trim() } : {}),
        };
        await api.put(base, { expected_revision: revision, ...values }); reset(); setNotice("Workspace delivery settings saved. No messages sent.");
      })}>Save notification channels</Button>
    </fieldset>
  </section>;
}
