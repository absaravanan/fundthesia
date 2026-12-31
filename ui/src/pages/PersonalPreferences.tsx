import { SelectField, SelectOption } from "../components/SelectField";
import { FollowingPreferences } from "../components/intel/FollowingPreferences";
import { useEffect, useState } from "react";
import { api, friendly } from "../api";
import { useApp } from "../context";
import { useApi } from "../hooks";
import { Loading, PageHead } from "../components/ui";
import { Button } from "../components/ui/button";

export default function PersonalPreferences() {
  const { data, error, reload } = useApi<Record<string, unknown>>("/intel/preferences");
  const { readOnly, asOf, toast } = useApp();
  const [values, setValues] = useState<Record<string, unknown>>({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (data) setValues(data); }, [data]);
  return <><PageHead title="Personal preferences" sub="Preferences for your research assistant in this workspace. These do not change shared workspace settings." />
    {!data ? <Loading error={error} /> : <form className="panel configuration-fields" onSubmit={async (event) => {
      event.preventDefault(); if (busy || readOnly || asOf) return; setBusy(true);
      try { await api.put("/intel/preferences", values); toast("Personal preferences saved", "ok"); reload(); }
      catch (exception) { toast(friendly(exception), "error"); } finally { setBusy(false); }
    }}><fieldset disabled={readOnly || Boolean(asOf) || busy} className="configuration-fields">
      <label>Preferred language<SelectField aria-label="Preferred language" value={String(values.language ?? "")} onValueChange={selectedValue => setValues({ ...values, language: selectedValue })}><SelectOption value="">Workspace default</SelectOption><SelectOption value="en">English</SelectOption><SelectOption value="de">German</SelectOption>{values.language && !["en", "de"].includes(String(values.language)) ? <SelectOption value={String(values.language)}>{String(values.language)}</SelectOption> : null}</SelectField></label>
      <label>Research preferences<textarea value={String(values.research_preferences ?? "")} placeholder="What should the assistant prioritize or explain in more detail?" onChange={(event) => setValues({ ...values, research_preferences: event.target.value })} /></label>
      <Button type="submit" disabled={busy}>Save personal preferences</Button>
    </fieldset></form>}
    <FollowingPreferences />
  </>;
}
