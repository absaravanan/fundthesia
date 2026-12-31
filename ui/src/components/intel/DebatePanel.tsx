import { RunLink } from "../../components/RunLink";
import { useState } from "react";
import { Link } from "react-router";
import { api, type Debate, type FollowUpT } from "../../api";
import { useApp } from "../../context";
import { arr, num, obj, pct, str, usd } from "../../format";
import { useAction } from "../../hooks";
import { CitedText } from "./CitationChip";
import { CruxRow } from "./CruxRow";

type Side = "bull" | "bear";
interface Arg { text: string; weight?: number; rebuttal?: string }

function sentences(t: string): string[] {
  return t.split(/(?<=[.!?])\s+(?=[A-Z0-9“"(])/).map((s) => s.trim()).filter(Boolean);
}

function argsOf(v: Debate["bull"]): { args: Arg[]; rebuttal?: string } {
  if (!v) return { args: [] };
  if (typeof v === "string") return { args: sentences(v).map((text) => ({ text })) };
  const listed = arr(v.args);
  const args: Arg[] = listed.length
    ? listed.map((a) => (typeof a === "string" ? { text: a } : { text: str(obj(a).text ?? obj(a).claim), weight: Number(obj(a).weight) || undefined, rebuttal: obj(a).rebuttal ? str(obj(a).rebuttal) : undefined }))
    : sentences(str(v.opening)).map((text) => ({ text }));
  return { args, rebuttal: v.rebuttal ? str(v.rebuttal) : undefined };
}

function Weight({ w }: { w?: number }) {
  if (!w) return null;
  const n = Math.max(0, Math.min(4, Math.round(w <= 1 ? w * 4 : w)));
  return <span className="mono small muted" aria-label={`weight ${n} of 4`}>{"●".repeat(n)}{"○".repeat(4 - n)}</span>;
}

function Column({ side, data }: { side: Side; data: { args: Arg[]; rebuttal?: string } }) {
  const icon = side === "bull" ? "▲" : "▼";
  return (
    <div className={`side ${side}`} data-testid={`debate-${side}`}>
      <h4 className="label" style={{ color: side === "bull" ? "var(--agent)" : "var(--bear)" }}><span aria-hidden>{icon}</span> {side} case</h4>
      {data.args.length === 0 ? <div className="small muted">No surviving arguments.</div> : (
        <ol>{data.args.map((a, i) => <li key={i}><CitedText text={a.text} /> <Weight w={a.weight} />
          {a.rebuttal && <div className="small muted">rebuttal: <CitedText text={a.rebuttal} /></div>}</li>)}</ol>
      )}
      {data.rebuttal && <div className="small" style={{ marginTop: 8 }}><span className="label">{side} rebuttal</span> <CitedText text={data.rebuttal} /></div>}    </div>
  );
}

function falsifiers(v: unknown): { side?: string; text: string }[] {
  if (Array.isArray(v)) return v.map((x) => (typeof x === "string" ? { text: x } : { side: str(obj(x).side), text: str(obj(x).text ?? obj(x).falsifier ?? x) }));
  return Object.entries(obj(v)).map(([side, t]) => ({ side, text: str(t) }));
}

/** Bull vs bear: symmetric columns, judge lean, cruxes with watch toggles, falsifiers, struck arguments collapsed. */
export function DebatePanel({ debate, insightId, followups = [], onChange }: {
  debate?: Debate | null; insightId?: string; followups?: FollowUpT[]; onChange?: () => void;
}) {
  const { readOnly: accountReadOnly, asOf } = useApp();
  const readOnly = accountReadOnly || Boolean(asOf);
  const act = useAction();
  const [watched, setWatched] = useState<Record<string, string | null>>({});
  const [busy, setBusy] = useState<string | null>(null);
  if (!debate) return null;
  const j = debate.judge ?? {};
  const bull = argsOf(debate.bull), bear = argsOf(debate.bear);
  const struck = Array.isArray(debate.struck) ? debate.struck : [];
  const nStruck = typeof debate.struck === "number" ? debate.struck : struck.length;
  const cruxes = arr(j.cruxes).map((c) => (typeof c === "string" ? c : str(obj(c).text ?? obj(c).crux ?? c)));
  const fals = falsifiers(j.falsifiers);
  const lean = str(j.lean || "neutral");
  const leanIcon = lean === "bull" ? "▲" : lean === "bear" ? "▼" : "–";

  const fuFor = (t: string) => followups.find((f) => f.kind === "crux" && f.text === t && f.status !== "expired");
  const isWatched = (t: string) => (t in watched ? watched[t] !== null : Boolean(fuFor(t)));

  const toggle = async (t: string) => {
    setBusy(t);
    const existing = t in watched ? watched[t] : fuFor(t)?.id ?? null;
    if (existing) {
      const r = await act(() => api.patch(`/intel/watch/${existing}`, { status: "expired" }), "Stopped monitoring this question");
      if (r !== undefined) setWatched((w) => ({ ...w, [t]: null }));
    } else {
      const r = await act(() => api.post<{ id?: string }>("/intel/watch", { text: t, kind: "crux", insight_id: insightId }), "Monitoring this question — see Overview for updates");
      if (r !== undefined) setWatched((w) => ({ ...w, [t]: r?.id ?? "new" }));
    }
    setBusy(null);
    onChange?.();
  };

  return (
    <section className="panel debate" data-testid="debate-panel">
      <div className="row between">
        <h3 className="label">Bull vs bear</h3>
        <span className="small muted">
          {[j.model && `judge: ${j.model}`, j.rounds != null && `${j.rounds} rounds`, debate.cost_usd != null && usd(debate.cost_usd),
            debate.trigger && `trigger: ${debate.trigger}`].filter(Boolean).join(" · ")}
        </span>
      </div>
      {debate.visibility === "private" ? <div className="banner" role="note" style={{ marginTop: 8 }}>Private analysis · Does not change the shared insight.</div> : debate.shadow && <div className="banner shadow" role="note" style={{ marginTop: 8 }}>Evaluation only · Not used in published analysis</div>}
      <div className="row" style={{ margin: "8px 0 12px" }}>
        <span className="label">our lean</span>
        <b>{leanIcon} {lean}</b>
        {j.p != null && <span className="num">Model estimate {pct(j.p)}</span>}
        {j.width != null && <span className="small muted">width {num(j.width, 2)}</span>}
        {j.contested && <span className="badge b-contested">Analysis disagrees</span>}
        <span className="badge warn">Predictive accuracy not yet established</span>
        {debate.risk_veto?.requested && <span className="small muted">risk veto: {debate.risk_veto.requested} → {debate.risk_veto.applied}</span>}
      </div>
      <div className="cols-2">
        <Column side="bull" data={bull} />
        <Column side="bear" data={bear} />
      </div>
      {cruxes.length > 0 && (
        <div style={{ marginTop: 12 }}>
          <h4 className="label">Key uncertainties</h4>
          {cruxes.map((c) => {
            const fu = fuFor(c);
            return <CruxRow key={c} text={c} status={fu?.status} due={fu?.due_at} watched={isWatched(c)} busy={busy === c || readOnly}
              onToggle={() => toggle(c)} />;
          })}
        </div>
      )}
      {fals.length > 0 && (
        <div style={{ marginTop: 12 }}>
          <h4 className="label">What would prove each side wrong</h4>
          <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
            {fals.map((f, i) => <li key={i}>{f.side && <b>{f.side === "bull" ? "▲ bull" : f.side === "bear" ? "▼ bear" : f.side} wrong if </b>}<CitedText text={f.text} /></li>)}
          </ul>
        </div>
      )}
      <details style={{ marginTop: 12 }} data-testid="struck">
        <summary>Excluded arguments ({nStruck})</summary>
        {struck.length === 0 ? <div className="small muted">{nStruck ? `${nStruck} struck (details not stored).` : "None struck."}</div> : (
          <ul className="small" style={{ paddingLeft: 18 }}>
            {struck.map((s, i) => {
              const o = typeof s === "string" ? { text: s, reason: "uncited" } : { text: str(s.text), reason: s.reason ?? "uncited", side: s.side };
              return <li key={i}><span className="struck">{o.text}</span> <span className="badge">{o.side ? `${o.side} · ` : ""}{o.reason}</span></li>;
            })}
          </ul>
        )}
      </details>
      {debate.run_id && <div className="small" style={{ marginTop: 8 }}><RunLink id={debate.run_id}>Run trace →</RunLink></div>}
    </section>
  );
}
