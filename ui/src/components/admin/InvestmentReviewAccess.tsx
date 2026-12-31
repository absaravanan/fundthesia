import { TableRegion } from "../ui";
import { useState } from "react";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
import type { ReviewerAccess } from "../investments/reviewTypes";

export function InvestmentReviewAccess() {
  const { configuration } = useApp();
  if (!configuration?.navigation.some(view => view.capability === "portfolio")) return null;
  return <ReviewAccess />;
}

function ReviewAccess() {
  const { workspaceChange, readOnly, asOf } = useApp();
  const { data, error, reload } = useApi<ReviewerAccess>("/intel/investments/reviewers");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  const disabled = busy || readOnly || Boolean(asOf || workspaceChange);
  return <section className="panel stack" aria-label="Investment reviewer access"><h2>Investment review access</h2>
    <p className="small muted">Review authority is granted explicitly. Administrators do not automatically receive it. Each submission names one independent reviewer and shares only selected content. Removing and re-adding membership does not restore an old grant.</p>
    {(failure || error) && <p role="alert">{failure || error}</p>}
    {!data ? <button onClick={reload}>Load reviewer access</button> : !data.reviewers.length ? <p className="small muted">No investment reviewers configured.</p> : <TableRegion label="Investment reviewer access table"><table><thead><tr><th>Member</th><th>Reviewer status</th><th>Grant</th></tr></thead><tbody>{data.reviewers.map(person => <tr key={person.user_id}><td>{person.name}{person.self ? " (you)" : ""}</td><td>{person.enabled ? "Enabled" : person.eligible ? "Not granted" : "Not eligible: writable analyst access required"}</td><td><button disabled={disabled || !data.can_manage || (!person.eligible && !person.enabled)} onClick={async () => {
      if (disabled) return; setBusy(true); setFailure("");
      try { await api.post("/intel/investments/reviewers/grants", { user_id: person.user_id, enabled: !person.enabled, expected_version: person.version }); reload(); }
      catch (e) { setFailure(friendly(e)); } finally { setBusy(false); }
    }}>{person.enabled ? "Revoke investment review" : "Grant investment review"}</button></td></tr>)}</tbody></table></TableRegion>}
  </section>;
}
