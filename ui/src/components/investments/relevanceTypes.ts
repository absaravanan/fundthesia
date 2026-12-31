export interface EconomicRelationship {
  id: string; record_id: string; previous_id: string | null; superseded?: boolean; subject_id: string; instrument_id: string;
  subject_name: string; instrument_name: string; visibility: "private" | "workspace"; owner_id: string;
  definition: { driver: string; mechanism: string; channel: string; direction: string; horizon_months: number;
    sensitivity: { low: string; high: string; numerator_unit: string; denominator_unit: string; method: string } | null };
  evidence_ids: string[]; valid_from: string; valid_to: string | null; recorded_at: string;
}
export interface FundAssessment {
  id: string; record_id: string; previous_id: string | null; superseded?: boolean; fund_id: string; finding_id: string; instrument_id: string;
  relationship_id: string | null; published_assumption_id: string | null; comparison_id: string | null;
  assessment: { input_direction: string; effect: string; material_invalidation: boolean; catalyst_due_at: string | null;
    novelty: string; feedback: string; rationale: string };
  evidence_ids: string[]; recorded_at: string; owner_id: string; visibility: "private" | "workspace";
}
export interface RelevanceSummary {
  fund_id: string; fund_name: string; snapshot_id: string | null; status: string; review_priority: string;
  direction: string; reason: string; novelty: string; sample_inputs: boolean; knowledge_cutoff: string;
  exposures: { instrument_id: string; instrument_name: string; holding_status: string; weight: string | null;
    direction: string; fund_direction: string; review_priority: string; reasons: string[];
    mechanisms: { relationship_id: string; subject_id: string; driver: string; mechanism: string; channel: string;
      direction: string; horizon_months: number; source_eligible: boolean; evidence_ids: string[] }[] }[];
  affected_assumptions: { id: string; record_id: string; title: string; thesis_id: string | null; importance: string;
    effect: string; material_invalidation: boolean; assessment_id: string; rationale: string;
    current_revision: boolean; visibility: string }[];
}
export interface FundRelevance extends RelevanceSummary {
  assessment_status?: string;
  next_action?: string;
  finding: { id: string; claim: string; status: string; revision: number };
  private_sources_unavailable?: boolean; visibility: string; input_hash: string; snapshot_effective_at: string | null;
  evidence_ids: string[]; limitations: string[]; rule_version: string;
  policy: { id: string | null; material_weight: string; significant_relative_change: string; urgent_days: number; rationale: string };
  rule_contributions: { rule: string; priority: string; assessment_id: string; reason: string }[];
  coverage: { freshness_status: string; holdings_scope: string; sample_inputs: boolean } | null;
}
