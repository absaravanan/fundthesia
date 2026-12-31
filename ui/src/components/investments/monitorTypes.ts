export interface MonitorEvaluation {
  id: string; monitor_id: string; knowledge_cutoff: string; recorded_at: string; status: string;
  result: ConditionResult;
}
export interface ConditionResult {
  status: string; reason: string; explanation: string; input_ids: string[]; evidence_ids: string[];
  sample_inputs: boolean; limitations?: string[]; children?: ConditionResult[];
}
export interface Monitor {
  id: string; record_id: string; previous_id: string | null; fund_id: string; assignee_id: string; title: string;
  condition: Record<string, unknown>; description: string; assignee_name: string; visibility: "private" | "workspace"; owner_id: string; due_at: string | null;
  max_source_age_days: number; cadence_minutes: number; priority: string; follow_up_days: number;
  state: string; revision: string; recorded_at: string; latest_evaluation: MonitorEvaluation | null; latest_evaluation_unavailable?: boolean;
  successor_id?: string | null;
  schedule?: { automatic_checks_enabled_current: boolean; reason: string; cadence_due_at: string | null; sweep_interval_minutes: number; effective_cadence_minutes?: number; minimum_interval_minutes?: number; basis: string };
  history: { id: string; action: string; rationale: string; actor_id: string; recorded_at: string }[];
}
export interface MonitorOccurrence {
  id: string; monitor_id: string; state: "proposed" | "confirmed" | "dismissed"; recorded_at: string; review_revision?: string | null;
  evaluation: MonitorEvaluation;
  history: { id: string; action: string; rationale: string; actor_id: string; recorded_at: string }[];
}
export interface ReviewItem {
  history_included?: boolean; history_count?: number; state_at?: string;
  legacy_follow_up?: { source: { id: string; text: string; status: string; rule: Record<string, unknown> | null }; source_revision: string; qualification: string } | null;
  id: string; fund_id: string; fund_name: string; title: string; description: string; owner_id: string;
  visibility: "private" | "workspace"; source_kind: string; finding_id: string | null;
  published_review_id: string | null; monitor_id: string | null; occurrence_id: string | null;
  observation_check_id?: string | null;
  evidence_ids: string[]; recorded_at: string; assignee_id: string; assignee_name: string;
  assignee_active: boolean; due_at: string; priority: string; status: "open" | "resolved";
  resolution: string | null; resolution_id: string | null; resolution_reason: string | null;
  overdue: boolean; revision: string;
  initial_assignee_id: string; initial_due_at: string; initial_priority: string;
  history: { id: string; action: string; rationale: string; actor_id: string; recorded_at: string; values: { assignee_id?: string; due_at?: string; priority?: string; resolution?: string; resolution_id?: string } }[];
}
export interface MonitoringReferences {
  funds: { id: string; name: string }[]; subjects: { id: string; name: string; kind: string }[];
  assignees: { id: string; name: string }[];
}
export interface MetricOption { id: string; name: string; unit: string; period_kind: string }
export interface InvestmentPage<T> { items: T[]; next_cursor: string | null; knowledge_cutoff: string; unavailable_count?: number }
