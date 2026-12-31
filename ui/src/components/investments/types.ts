export interface PortfolioCoverage {
  holdings_scope: "complete_snapshot" | "partial_disclosure" | "legacy_unreconciled" | "unavailable";
  known_weight_fraction: string | null;
  priced_weight_fraction: string | null;
  undisclosed_weight_fraction: string | null;
  gross_exposure: string | null;
  net_exposure: string | null;
  sample_inputs: boolean;
  freshness_status: "current" | "stale" | "unknown";
  limitations: string[];
}

export interface ImportedPosition {
  instrument_id: string; name: string; ticker: string | null; asset_class: string; currency: string;
  quantity: string | null; market_value: string | null; weight: string;
}

export interface PortfolioSnapshot {
  id: string; fund_id: string; source_name: string; effective_at: string; recorded_at: string;
  base_currency: string; nav: string | null; exposure_basis: string; import_id: string;
  positions: ImportedPosition[]; coverage: PortfolioCoverage;
}

export interface PortfolioImport {
  id: string; fund_id: string; source_name: string; filename: string; effective_at: string;
  recorded_at: string; scope: string; base_currency: string; status: "staged" | "accepted";
  revision: string; snapshot_id: string | null; sample: boolean;
  validation_counts?: { positions: number; errors: number; warnings: number };
  details_included?: boolean;
  validation_page?: { position_offset: number; issue_offset: number; limit: number; next_position_offset: number | null; next_issue_offset: number | null } | null;
  validation: {
    valid: boolean; errors: { row: number | null; code: string; message: string }[];
    method?: string | null;
    warnings: { row: number | null; code: string; message: string }[];
    positions: ImportedPosition[]; net_weight: string; gross_weight: string;
  };
}

export interface PortfolioContextData {
  fund_id: string; knowledge_cutoff: string; snapshot: PortfolioSnapshot | null;
  coverage: PortfolioCoverage; imports: PortfolioImport[]; can_import: boolean;
}

export function financialPercent(value: string | null, digits = 1) {
  return value === null ? "Unknown" : new Intl.NumberFormat(undefined, {
    style: "percent", maximumFractionDigits: digits,
  }).format(Number(value));
}

export interface PortfolioSnapshotSummary {
  id: string; fund_id: string; source_name: string; scope: string; effective_at: string; recorded_at: string;
  base_currency: string; nav: string | null; exposure_basis: string; import_id: string; accepted_by: string;
  input_hash: string; coverage: PortfolioCoverage; position_count: number; positions_included: false;
  source_provenance?: { extraction?: string; url?: string; page?: number; publication_date?: string | null; publication_date_status?: string; limitation?: string; document?: string; currency_basis?: string };
}
export interface PortfolioSummaryData {
  fund_id: string; knowledge_cutoff: string; effective_at: string; snapshot: PortfolioSnapshotSummary | null;
  coverage: PortfolioCoverage; can_import: boolean;
}
