import { Link } from "react-router";

export interface PortfolioChatContext { fund_id: string; fund_name?: string; snapshot_id?: string | null; holdings_effective_at?: string | null }
export interface PortfolioStep { id: string; tool: string; status: string; plan?: { id?: string; step?: string; status?: string; note?: string }[]; goal?: { id: string; objective: string; status: string; criteria_met: number; criteria_total: number; turns_used: number; max_turns: number }; specialist?: { agent: string; status: string; finding_count: number; missing_input_count: number }; operation_id?: string; links?: {label: string; url: string}[] }

export function PortfolioProgress({ steps }: { steps: PortfolioStep[] }) {
  const plan = [...steps].reverse().find(step => step.plan)?.plan;
  return <div className="stack small" aria-label="Agent activity">
    {plan && <ol className="plan-steps" aria-label="Plan">{plan.map((item, index) => <li key={item.id ?? index} className={`plan-step ${item.status ?? "pending"}`}>
      <span aria-hidden="true">{MARK[item.status ?? "pending"] ?? "○"}</span> {item.step} <span className="muted">· {LABEL[item.status ?? "pending"] ?? item.status}</span>
      {item.note && <span className="muted"> — {item.note}</span>}</li>)}</ol>}
    {steps.filter(step => step.specialist || step.operation_id).map(step => <div className="card" key={step.id}>
      {step.specialist ? <><strong>{step.specialist.agent.replaceAll("_", " ")}</strong> · {step.specialist.status}<p>{step.specialist.finding_count} cited findings · {step.specialist.missing_input_count} missing inputs</p></> : <><strong>{operationLabel(step.operation_id)}</strong> · {step.status}</>}
      {step.links?.filter(link => link.url.startsWith('/intel/reports/')).map(link => <p key={link.url}><Link to={link.url}>{link.label}</Link></p>)}
    </div>)}
  </div>;
}

const MARK: Record<string, string> = { pending: "○", in_progress: "◐", completed: "✓", done: "✓", skipped: "–", blocked: "!" };
const LABEL: Record<string, string> = { pending: "to do", in_progress: "in progress", completed: "done", done: "done", skipped: "skipped", blocked: "blocked" };

function operationLabel(id?: string) {
  if (!id) return "Portfolio research";
  if (id === "portfolio.funds.get") return "Finding available funds";
  if (id.includes("snapshot_history")) return "Reviewing holdings history";
  if (id.includes("portfolio_summary")) return "Reviewing portfolio coverage";
  if (id.includes("investment_reports.preview")) return "Preparing a report preview";
  if (id.includes("investment_reports.save")) return "Saving the approved report";
  if (id.includes("investment_monitoring.create_item")) return "Creating the approved follow-up";
  return "Portfolio research";
}
