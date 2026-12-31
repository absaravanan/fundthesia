import { useApp } from "../../context";
import { audienceInfo } from "../../workspace";
import { arr, obj, str } from "../../format";
import { ExposurePath } from "./ExposurePath";

export interface WhyFlaggedT {
  features?: Record<string, unknown>; gates?: unknown;
  materiality?: { row?: string; rationale?: string; inputs?: Record<string, unknown>; tier?: string } | null;
  routing?: Record<string, { decision?: string; rule?: string } | string | null>; exposure_path?: unknown; score_version?: string;
}

function gateList(g: unknown): [string, boolean | null, string][] {
  if (Array.isArray(g)) {
    return g.map((x, i) => {
      const o = obj(x);
      return [str(o.gate ?? o.name ?? o.id ?? i), o.passed === undefined ? (o.ok === undefined ? null : Boolean(o.ok)) : Boolean(o.passed), str(o.reason ?? "")];
    });
  }
  return Object.entries(obj(g)).map(([k, v]) => {
    if (typeof v === "boolean") return [k, v, ""];
    const o = obj(v);
    if ("passed" in o || "ok" in o) return [k, Boolean(o.passed ?? o.ok), str(o.reason ?? o.rule ?? "")];
    return [k, null, str(v)];
  });
}

/** Renders the stored engine trace exactly (no regenerated text), with the score_version for replay. */
export function WhyFlagged({ wf }: { wf?: WhyFlaggedT | null }) {
  const { configuration } = useApp();
  if (!wf) return <div className="small muted">No engine trace stored for this insight.</div>;
  const gates = gateList(wf.gates);
  const m = wf.materiality ?? {};
  const feats = Object.entries(wf.features ?? {});
  const inputs = Object.entries(obj(m.inputs));
  const routes = Object.entries(wf.routing ?? {});
  return (
    <div className="stack small" data-testid="why-flagged">
      {gates.length > 0 && (
        <div>
          <span className="label">gates</span>{" "}
          {gates.map(([k, ok, why]) => (
            <span key={k} className={`badge ${ok === false ? "bad" : ok ? "ok" : ""}`} title={why} style={{ marginRight: 4 }}>
              {ok === false ? "✕" : ok ? "✓" : "·"} {k}
            </span>
          ))}
        </div>
      )}
      <div>
        <span className="label">materiality</span>{" "}
        {m.row ? <code>row {m.row}</code> : <span className="muted">no row fired</span>}
        {m.tier && <> · {m.tier}</>}
        {m.rationale && <div>“{m.rationale}”</div>}
        {inputs.length > 0 && <div className="muted mono">{inputs.map(([k, v]) => `${k}=${str(v)}`).join(" · ")}</div>}
      </div>
      {feats.length > 0 && (
        <div>
          <span className="label">features</span>
          <div className="mono muted" style={{ fontSize: 12 }}>{feats.map(([k, v]) => `${k}=${typeof v === "number" ? +v.toFixed(3) : str(v)}`).join(", ")}</div>
        </div>
      )}
      {routes.length > 0 && (
        <div>
          <span className="label">route</span>{" "}
          {routes.map(([aud, r]) => {
            const o = typeof r === "string" ? { decision: r } : (r ?? {});
            return <span key={aud} style={{ marginRight: 10 }}>{audienceInfo(configuration, aud).name}: <b>{o.decision ?? "–"}</b>{o.rule ? <> (row <code>{o.rule}</code>)</> : null}</span>;
          })}
        </div>
      )}
      {wf.exposure_path != null && (
        <div><span className="label">exposure</span>
          {arr(wf.exposure_path).length ? arr(wf.exposure_path).map((p, k) => <ExposurePath key={k} p={p as never} />) : <ExposurePath p={wf.exposure_path as never} />}
        </div>
      )}
      <div className="muted">score_version <code>{wf.score_version ?? "–"}</code> · this is the stored trace from when it was flagged</div>
    </div>
  );
}
