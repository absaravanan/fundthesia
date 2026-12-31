import type { Forecast } from "../../api";
import { ARROW, DIR_LABEL, dirOf, num, pct } from "../../format";

/** A model estimate is separate from evidence of applicable predictive skill. */
export function ForecastBlock({ f, lean, p }: { f?: Forecast | null; lean?: string | null; p?: number | null }) {
  if (!f) return <div className="small muted">This finding’s displayed revision has no forecast.</div>;
  if (f.withheld) {
    return (
      <div className="forecast small" data-testid="forecast-withheld">
        <span className="badge bad">⊘ withheld</span> Forecast withheld: {f.withheld}. The event above still stands.
      </div>
    );
  }
  const d = dirOf(f.direction);
  const r = f.reliability;
  const prob = p ?? f.p;
  return (
    <div className="forecast stack" data-testid="forecast">
      <div className="row">
        <span className={`dir ${d}`} aria-label={DIR_LABEL[d]}>{ARROW[d]}</span>
        <b className="mono">{f.ticker ?? "–"}</b>
        <span className="muted">{DIR_LABEL[d]}</span>
        {f.horizon_days != null && <span className="badge">{f.horizon_days}{f.probability_event ? " trading observations" : "d horizon"}</span>}
        {(lean ?? f.lean) && <span className="small">lean <b>{lean ?? f.lean}</b></span>}
        {prob != null && <span className="small num">Model estimate {pct(prob)}</span>}
      </div>
      <div className="small"><span className="badge warn">Predictive accuracy not yet established</span>{" "}
        <span className="muted">{r?.reason ?? "No applicable prospective evaluation is available. Settlement counts alone do not establish calibration."} The model estimate is an unvalidated assessment.</span></div>
      {f.basis && <div className="small muted">basis: {f.basis}</div>}
    </div>
  );
}
