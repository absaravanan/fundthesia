import { Link, useSearchParams } from "react-router";
import { useApp } from "../../context";

export interface ResearchSelection { origin_type: "finding" | "record" | "thesis" | "portfolio_position"; origin_id: string; question?: string; fund_id?: string | null; snapshot_id?: string | null }
export interface ResearchContext extends ResearchSelection { title: string; record_ids: string[]; evidence_ids: string[]; cutoff: string; origin_url: string; summary: string; privacy: string }
export function researchSelection(value: ResearchSelection): ResearchSelection {
  return { origin_type: value.origin_type, origin_id: value.origin_id, question: value.question ?? "", fund_id: value.fund_id ?? null, snapshot_id: value.snapshot_id ?? null };
}
export function ResearchAction({ selection, label = "Investigate" }: { selection: ResearchSelection; label?: string }) {
  const { configuration, asOf } = useApp();
  const [params] = useSearchParams();
  if (configuration && !configuration.navigation.some(view => view.capability === "chat")) return null;
  const query = new URLSearchParams({ origin_type: selection.origin_type, origin_id: selection.origin_id });
  const fund = selection.fund_id ?? params.get("fund");
  const snapshot = selection.snapshot_id ?? params.get("portfolio_snapshot");
  if (fund) query.set("fund_id", fund);
  if (snapshot && fund) query.set("snapshot_id", snapshot);
  if (asOf) query.set("as_of", asOf);
  return <Link className="btn primary" to={`/intel/ask?${query}`}>{label}</Link>;
}
