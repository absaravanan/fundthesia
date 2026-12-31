export interface RiskDataset {
  id: string; previous_id: string | null; fund_id: string; title: string; source_name: string; base_currency: string;
  window_start: string; window_end: string; sample_inputs: boolean; visibility: string; owner_id: string; content_hash: string;
  access: { enabled: boolean; allow_report_export: boolean; revision: number };
  validation: { period_count: number; instrument_count: number; observations: number; expected_cells: number; complete_all_instrument_periods: number; missing_or_unusable_cells: number; qualification: string };
}
export interface RiskEstimate {
  status: string; reason: string; dataset_id?: string; method?: string | null; source_name?: string; base_currency?: string;
  sample_size?: number; minimum_periods?: number; calendar?: string; valuation_timezone?: string; close_alignment?: string;
  adjustment_basis?: string; fx_basis?: string; return_basis?: string; missing_instruments?: string[];
  source_window?: { start: string; end: string }; estimation_window?: { start: string; end: string } | null;
  covariance_instruments?: string[]; covariance_matrix?: string[][]; matrix_rank?: number;
  dropped_periods?: { period_index: number; start: string; end: string; missing_instruments: string[] }[];
  current_period_volatility?: string | null; proposed_period_volatility?: string | null; period_volatility_change?: string | null;
  current_annualized_volatility?: string | null; proposed_annualized_volatility?: string | null; annualized_volatility_change?: string | null;
  annualization?: { periods_per_year: number; rationale: string } | null;
  covered_sleeve?: { current_period_volatility: string | null; proposed_period_volatility: string | null } | null;
  contributions?: { instrument_id: string; current_period_volatility_contribution: string | null; proposed_period_volatility_contribution: string | null }[];
  warnings?: string[];
}
