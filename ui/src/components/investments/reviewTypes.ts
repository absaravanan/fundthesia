export type ReviewKind = "assumption" | "decision";
export type ReviewState = "submitted" | "approved" | "returned" | "withdrawn";
export interface EventExpectation { entity_id: string; event_key: string; expected_status: "announced" | "occurred" | "delayed" | "cancelled"; not_after: string }
export interface ResearchPayload {
  authored_by_agent?: string | null;
  kind: ReviewKind; record_id: string; fund_id: string; title: string; rationale: string;
  owner_id: string; recorded_at: string; review_due_at: string; sample_inputs?: boolean; fund_name?: string;
  thesis_id?: string | null; statement?: string; importance?: string; invalidation?: string;
  event_expectation?: EventExpectation | null; conviction?: string | null; expectation_id?: string | null;
  expectation?: { expected_range?: { lower: string; upper: string } | null; value: { value: string; unit: string; currency: string | null }; metric_id: string; period: { start: string; end: string } } | null;
  snapshot_id?: string; instrument_id?: string | null; action?: string; proposed_weight?: string | null;
  current_weight?: string | null; alternatives?: string[]; risks?: string[]; expected_outcome?: string;
  portfolio_context?: { effective_at: string; base_currency: string; coverage: { holdings_scope: string; limitations: string[] } };
}
export interface InvestmentRevision extends ResearchPayload {
  id: string; previous_id: string | null; evidence_ids: string[]; visibility: "private";
}
export interface SelectedEvidence { value: string; unit?: string | null; source_title?: string | null; source_url?: string | null; available_at: string }
export interface Submission {
  id: string; revision_id: string; kind: ReviewKind; fund_id: string; owner_id: string; reviewer_id: string;
  target: "reviewer" | "workspace"; state: ReviewState; payload: ResearchPayload; evidence: SelectedEvidence[];
  recorded_at: string; can_review: boolean; history_included?: boolean; knowledge_cutoff?: string;
  events: { id: string; action: string; rationale: string; outcome: { thesis_assessment: string; process_assessment: string; price_outcome: string; lessons: string } | null; actor_id: string; recorded_at: string }[];
}
export interface PublishedReview {
  is_current?: boolean; current_publication_id?: string; knowledge_cutoff?: string;
  id: string; record_id: string; kind: ReviewKind; fund_id: string; payload: ResearchPayload;
  evidence: SelectedEvidence[]; authored_by: string; approved_by: string; published_at: string;
}
export interface ReviewPreview {
  revision_id: string; kind: ReviewKind; reviewer_id: string; target: "reviewer" | "workspace";
  payload: ResearchPayload; evidence: SelectedEvidence[]; preview_hash: string; sharing: string;
}
export interface ReviewerAccess {
  reviewers: { user_id: string; name: string; eligible: boolean; enabled: boolean; version: number; self: boolean }[];
  can_manage: boolean; independent_review: boolean;
}
export interface InvestmentReferences {
  subjects: { id: string; name: string; kind: string }[];
  funds: { id: string; name: string }[];
  instruments: { id: string; name: string; ticker: string | null }[];
  theses: { id: string; name: string }[];
}
