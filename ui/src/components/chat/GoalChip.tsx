import { useState } from "react";
import { api, friendly } from "../../api";
import { Button } from "../ui/button";

export interface GoalCriterion { text: string; met: boolean; ev_ids: string[] }
export interface ChatGoal {
  id: string; objective: string; status: string; done_when: GoalCriterion[]; checks: string[];
  turns_used: number; max_turns: number; spent_usd: number; budget_usd: number;
  criteria_met: number; criteria_total: number; summary?: string | null; stop_reason?: string | null;
}

const STATUS: Record<string, string> = {
  active: "Working", paused: "Paused", complete: "Complete", blocked: "Blocked",
  abandoned: "Cleared", budget_exhausted: "Budget used", stopped: "Stopped",
};
const CHECKS: { id: string; label: string }[] = [
  { id: "delegation", label: "Require specialist checks" },
  { id: "research_review_gate", label: "Require research completion check" },
];

export const GOAL_HELP = "/goal <objective> sets a goal · /goal pause · /goal resume · /goal clear";

/** Parse a composer line. Returns null when it is not a /goal command. */
export function parseGoalCommand(text: string): { action: "show" | "set" | "clear" | "pause" | "resume"; objective?: string } | null {
  const match = /^\/goal(?:\s+([\s\S]*))?$/i.exec(text.trim());
  if (!match) return null;
  const rest = (match[1] ?? "").trim();
  if (!rest) return { action: "show" };
  const word = rest.toLowerCase();
  if (word === "clear" || word === "pause" || word === "resume") return { action: word };
  return { action: "set", objective: rest };
}

export function GoalChip({ conversationId, goal, disabled, onChange, onResume }: {
  conversationId: string; goal: ChatGoal; disabled?: boolean;
  onChange: (goal: ChatGoal) => void; onResume: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [criteria, setCriteria] = useState(goal.done_when.map(c => c.text).join("\n"));
  const [checks, setChecks] = useState<string[]>(goal.checks);
  const [error, setError] = useState("");
  const open = goal.status === "active" || goal.status === "paused";

  async function control(action: "clear" | "pause" | "resume") {
    try {
      const out = await api.post<{ goal: ChatGoal }>(`/conversations/${conversationId}/goal`, { action });
      onChange(out.goal); setError("");
      if (action === "resume") onResume();
    } catch (e) { setError(friendly(e)); }
  }
  async function save() {
    try {
      const done_when = criteria.split("\n").map(line => line.trim()).filter(Boolean).slice(0, 8);
      const out = await api.put<{ goal: ChatGoal }>(`/conversations/${conversationId}/goal`, {
        objective: goal.objective, done_when, checks, max_turns: goal.max_turns, budget_usd: goal.budget_usd });
      onChange(out.goal); setEditing(false); setError("");
    } catch (e) { setError(friendly(e)); }
  }

  return <section className="panel stack goal-chip" aria-label="Conversation goal">
    <div className="row between">
      <strong>Goal</strong>
      <span className={`badge ${goal.status === "complete" ? "ok" : open ? "" : "warn"}`}>{STATUS[goal.status] ?? goal.status}</span>
    </div>
    <p>{goal.objective}</p>
    <details open={editing || undefined}>
      <summary className="small muted">
        {goal.criteria_total ? `${goal.criteria_met} of ${goal.criteria_total} criteria met` : "No done-when criteria yet"} · turn {goal.turns_used} of {goal.max_turns} · ${goal.spent_usd.toFixed(2)} of ${goal.budget_usd.toFixed(2)}
      </summary>
      {!editing ? <div className="stack small">
        {goal.done_when.length > 0 && <ul>{goal.done_when.map((c, i) => <li key={i}>{c.met ? "✓" : "○"} {c.text}{c.met && c.ev_ids.length ? <span className="muted"> · {c.ev_ids.length} cited</span> : null}</li>)}</ul>}
        {goal.checks.length > 0 && <p className="muted">Checks: {goal.checks.map(id => CHECKS.find(c => c.id === id)?.label ?? id).join(", ")}</p>}
        {goal.summary && <p>{goal.summary}</p>}
        {goal.stop_reason && <p className="muted">Stopped because: {goal.stop_reason}</p>}
      </div> : <div className="stack small">
        <label>Done when (one per line)<textarea value={criteria} maxLength={2400} onChange={e => setCriteria(e.target.value)} /></label>
        {CHECKS.map(c => <label key={c.id} className="row"><input type="checkbox" checked={checks.includes(c.id)} onChange={e => setChecks(old => e.target.checked ? [...old, c.id] : old.filter(x => x !== c.id))} /> {c.label}</label>)}
        <p className="muted">Saving restarts the goal's turn and cost count.</p>
      </div>}
    </details>
    {error && <div className="error-box" role="alert">{error}</div>}
    <div className="row">
      {editing ? <><Button size="sm" onClick={save} disabled={disabled}>Save goal</Button><Button size="sm" variant="ghost" onClick={() => setEditing(false)}>Cancel</Button></> : <>
        {goal.status === "active" && <Button size="sm" variant="outline" onClick={() => control("pause")} disabled={disabled}>Pause</Button>}
        {["paused", "budget_exhausted", "stopped", "blocked"].includes(goal.status) && <Button size="sm" variant="outline" onClick={() => control("resume")} disabled={disabled}>Resume</Button>}
        {open && <Button size="sm" variant="ghost" onClick={() => { setCriteria(goal.done_when.map(c => c.text).join("\n")); setChecks(goal.checks); setEditing(true); }} disabled={disabled}>Edit</Button>}
        {open && <Button size="sm" variant="ghost" onClick={() => control("clear")} disabled={disabled}>Clear</Button>}
      </>}
    </div>
  </section>;
}
