import { useApi } from "../../hooks";
import { Loading, Section, Empty } from "../ui";
import { ContractLedger } from "./ContractLedger";
import { EntityLink } from "./EntityLink";

export function DirectoryResearch({ kind }: { kind: string }) {
  const { data, error } = useApi<{ sections: string[]; contracts: unknown[]; talent: { from: string; to: string; count: number }[] }>(`/intel/entities/research/summary?kind=${encodeURIComponent(kind)}`);
  if (!data) return <Loading error={error} />;
  return <div className="stack gap-4">
    {data.sections.includes("contracts") && <Section title="Compute contracts"><ContractLedger rows={data.contracts} /></Section>}
    {data.sections.includes("talent") && <Section title="People moving between subjects">{data.talent.length ? <ul>{data.talent.map(flow => <li key={`${flow.from}:${flow.to}`}><EntityLink id={flow.from} /> → <EntityLink id={flow.to} /> · {flow.count} recorded moves</li>)}</ul> : <Empty>No moves recorded between these subjects in the past 90 days. Coverage may be incomplete.</Empty>}</Section>}
  </div>;
}
