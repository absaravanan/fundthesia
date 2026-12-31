import { Link } from "react-router";
import type { Card, ExposurePathT } from "../../api";
import { useApp } from "../../context";
import { arr, day, num, obj, pct, str } from "../../format";
import { useApi } from "../../hooks";
import { Empty, Loading, Section } from "../ui";
import { CitationChip } from "./CitationChip";
import { ContractLedger } from "./ContractLedger";
import { EntityLink } from "./EntityLink";
import { ExposurePath } from "./ExposurePath";
import { InsightCard } from "./InsightCard";
import { LineChart, type Series } from "./LineChart";

interface MetricPoint { as_of?: string; value?: number; unit?: string; basis?: string; source_ev?: string }
interface Research {
  relationships?: { record_id: string; name: string; relationship: string; direction: string; evidence_id?: string }[]; source_evidence_ids?: string[];
  insights?: Card[]; timeline?: Record<string, unknown>[]; sections?: string[];
  kpis?: Record<string, MetricPoint[]>; contracts?: unknown[]; tickers?: (ExposurePathT | string)[];
  contributors?: { person_id: string; name?: string; key?: boolean; registered?: boolean; assessment_pending?: boolean; assessment?: { importance?: number; reason: string; decision: string; prompt_ref?: string; recorded_at?: string }; output_share?: number | null }[];
  moves?: { person_id: string; role?: string; joined?: string; left?: string }[];
  identities?: { platform: string; handle: string; confidence?: number; anchor?: string }[];
  affiliations?: { org: string; role?: string; from?: string; to?: string }[];
  talent?: { hiring?: Record<string, unknown>; attrition?: Record<string, unknown> } | null;
}

export function EntityResearch({ entityId }: { entityId: string }) {
  const { audience } = useApp();
  const { data, error } = useApi<Research>(`/intel/entities/${encodeURIComponent(entityId)}/research`);
  if (!data) return <Loading error={error} />;
  const enabled = new Set(data.sections ?? []);
  const timeline = data.timeline ?? [];
  const types = Array.from(new Set(timeline.flatMap(week => Object.keys(week).filter(key => key !== "week"))));
  const series: Series[] = types.map(type => ({ name: type, points: timeline.map(week => ({ x: str(week.week), y: Number(week[type] ?? 0) })) }));
  return <div className="stack gap-4">
    <Section title="Recent developments">
      {data.insights?.length ? data.insights.map(card => <InsightCard key={card.id} card={card} audience={audience} actions={false} />) : <Empty>No published findings about this subject in the past 12 weeks. Coverage may be incomplete.</Empty>}
      {series.length > 0 && <details><summary>Evidence activity over 12 weeks</summary><LineChart series={series} title="Findings per week by type" /></details>}
    </Section>
    <Section title="Evidence and sources">{data.source_evidence_ids?.length ? <div className="row">{data.source_evidence_ids.map(identifier => <CitationChip key={identifier} ev={identifier} />)}</div> : <p className="small muted">No currently accessible source evidence is recorded for this view.</p>}</Section>
    <Section title="Relationships">{data.relationships?.length ? <ul>{data.relationships.map((item, index) => <li key={`${item.record_id}:${item.relationship}:${index}`}><EntityLink id={item.record_id}>{item.name}</EntityLink> · {item.relationship.replaceAll("_", " ")} · {item.direction}{item.evidence_id && <CitationChip ev={item.evidence_id} />}</li>)}</ul> : <p className="small muted">No permitted relationships are recorded at this cutoff.</p>}</Section>
    {enabled.has("metrics") && <Section title="Key metrics">
      {!Object.keys(data.kpis ?? {}).length && <Empty>No configured metrics recorded for this subject.</Empty>}
      {Object.entries(data.kpis ?? {}).map(([metric, points]) => {
        const latest = points.at(-1);
        return <div key={metric}><div className="row between"><b>{metric.replaceAll("_", " ")}</b><span>{num(latest?.value, 2)} {latest?.unit} · {latest?.basis ?? "Unknown basis"} {latest?.source_ev && <CitationChip ev={latest.source_ev} />}</span></div><LineChart series={[{ name: metric, points: points.map(point => ({ x: str(point.as_of), y: point.value, estimate: point.basis !== "reported" })) }]} unit={latest?.unit} height={130} /></div>;
      })}
    </Section>}
    {enabled.has("exposure") && <Section title="Related public companies">{data.tickers?.length ? data.tickers.map((path, i) => <ExposurePath key={i} p={path} />) : <Empty>No public-company relationships recorded.</Empty>}</Section>}
    {enabled.has("contributors") && <Section title="Contributors">{data.contributors?.length ? <ul>{data.contributors.map(person => <li key={person.person_id}>{person.registered === false ? <span>{person.name ?? person.person_id} · Identity pending</span> : <Link to={`/intel/entities/${encodeURIComponent(person.person_id)}`}>{person.name ?? person.person_id}</Link>}{person.assessment_pending && <span> · Model assessment pending</span>}{person.assessment && <span>{!person.assessment_pending && person.assessment.importance != null && <> · Retained research priority {person.assessment.importance}/100</>} — {person.assessment.reason}<small className="muted"> · {person.assessment.prompt_ref} · {day(person.assessment.recorded_at)}</small></span>}{person.key && (person.assessment ? " · Selected to follow" : " · Legacy key contributor")}{person.output_share != null && ` · Output share ${pct(person.output_share, 1)}`}</li>)}</ul> : <Empty>No contributors recorded.</Empty>}</Section>}
    {enabled.has("moves") && <Section title="Role changes">{data.moves?.length ? <ul>{data.moves.map((move, i) => <li key={i}><EntityLink id={move.person_id} /> · {move.role ?? "Role not recorded"} · {move.left ? `Left ${day(move.left)}` : `Joined ${day(move.joined)}`}</li>)}</ul> : <Empty>No role changes recorded.</Empty>}</Section>}
    {enabled.has("contracts") && <Section title="Compute contracts"><ContractLedger rows={data.contracts ?? []} /></Section>}
    {enabled.has("identities") && <Section title="Identities">{data.identities?.length ? <ul>{data.identities.map((identity, i) => <li key={i}>{identity.platform} · {identity.handle}{identity.confidence != null && <span className="small muted"> · Identity resolution confidence {num(identity.confidence <= 1 ? identity.confidence * 100 : identity.confidence)}%</span>}{identity.anchor && ` · ${identity.anchor}`}</li>)}</ul> : <Empty>No resolved identities recorded.</Empty>}</Section>}
    {enabled.has("affiliations") && <Section title="Affiliations">{data.affiliations?.length ? <ul>{data.affiliations.map((affiliation, i) => <li key={i}><EntityLink id={affiliation.org} /> · {affiliation.role ?? "Role not recorded"}{affiliation.from && ` · From ${day(affiliation.from)}`}{affiliation.to && ` · To ${day(affiliation.to)}`}</li>)}</ul> : <Empty>No affiliations recorded.</Empty>}</Section>}
    {enabled.has("talent") && <Section title="Hiring and retention"><p className="small muted">Recorded hiring and contributor activity. Missing observations may reflect incomplete coverage.</p><details><summary>Recorded activity details</summary>{Object.entries(data.talent ?? {}).map(([key, value]) => <div key={key}><h3>{key}</h3>{Object.entries(obj(value)).map(([field, entry]) => <p key={field}>{field.replaceAll("_", " ")}: {typeof entry === "object" ? arr(entry).map(str).join(", ") || str(entry) : str(entry)}</p>)}</div>)}</details></Section>}
  </div>;
}
