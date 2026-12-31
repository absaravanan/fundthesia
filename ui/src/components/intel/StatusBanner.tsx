import { CircleDollarSign, Info, RotateCcw, ScanLine, TriangleAlert, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

const ICON: Record<string, LucideIcon> = { replay: RotateCcw, stale: TriangleAlert, budget: CircleDollarSign, shadow: ScanLine, info: Info };
const LABEL: Record<string, string> = { replay: "Replay", stale: "Stale data", budget: "Research limited by budget", shadow: "Evaluation only", info: "Note" };

export function StatusBanner({ kind, text, action }: { kind: string; text: ReactNode; action?: ReactNode }) {
  const k = ICON[kind] ? kind : "info";
  const Icon = ICON[k];
  return (
    <div className={`banner ${k}`} role={k === "budget" || k === "stale" ? "alert" : "status"} data-kind={k}>
      <Icon size={15} aria-hidden="true" /><b className="label" style={{ color: "inherit" }}>{LABEL[k]}</b>
      <span className="grow">{text}</span>{action}
    </div>
  );
}

export function StatusBanners({ banners, hideReplay }: { banners?: { kind: string; text: string }[] | null; hideReplay?: boolean }) {
  const list = (banners ?? []).filter((b) => !(hideReplay && b.kind === "replay"));
  if (!list.length) return null;
  return <div>{list.map((b, i) => <StatusBanner key={i} kind={b.kind} text={b.text} />)}</div>;
}
