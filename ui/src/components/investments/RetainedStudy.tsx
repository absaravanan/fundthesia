import { dt } from "../../format";
import { useApi } from "../../hooks";
import { Loading, Section, TableRegion } from "../ui";

interface StudyRecord {
  id: string; recorded_at: string; fingerprint: string; source_artifact: string; source_sha256: string; integrity_verified: boolean;
  study: { kind: "workflow" | "forecast"; title: string; status: string; method: string; evaluator_type: "ai" | "code"; summary: string;
    metrics: { label: string; value: string; detail: string }[]; limitations: string[];
    tables: { title: string; columns: string[]; rows: string[][] }[]; details: Record<string, unknown>; input_hashes: Record<string, string> };
}

export function RetainedStudy({ kind }: { kind: "workflow" | "forecast" }) {
  const resource = useApi<StudyRecord[]>(`/system/quality/studies/${kind}`);
  if (resource.error) return <div className="panel"><p role="alert">{resource.error}</p><button onClick={resource.reload}>Retry retained studies</button></div>;
  if (!resource.data) return <Loading label="Loading retained studies…" />;
  if (!resource.data.length) return null;
  const hasSimulation = resource.data.some(record => record.study.status.startsWith("retrospective_"));
  return <div className="stack" style={{ minWidth: 0 }}>{resource.data.map(record => {
    const study = record.study;
    return <Section key={record.id} title={study.title}>
      {hasSimulation && study.status === "blocked_missing_data" && <p className="permission-notice">Earlier audit snapshot, recorded before public price retrieval. The retrospective simulation is a separate study; genuine advance forecasts remain unavailable.</p>}
      <div className="row"><span className="badge warn">{study.status.startsWith("retrospective_") ? "Retrospective simulation · not live forecasts" : study.evaluator_type === "ai" ? "AI-only proxy evaluation" : "Code-based coverage audit"}</span><span className="badge">{study.status.replaceAll("_", " ")}</span><span className="small muted">Recorded {dt(record.recorded_at)}</span></div>
      <p>{study.summary}</p><p className="small muted">{study.method}</p>
      {study.metrics.length > 0 && <TableRegion label={`${study.title} metrics`}><table><thead><tr><th>Measure</th><th>Result</th><th>Interpretation</th></tr></thead><tbody>{study.metrics.map((metric, index) => <tr key={index}><th scope="row">{metric.label}</th><td>{metric.value}</td><td>{metric.detail}</td></tr>)}</tbody></table></TableRegion>}
      {study.tables.map((table, index) => <div key={index}><h4>{table.title}</h4><TableRegion label={table.title}><table><thead><tr>{table.columns.map((column, i) => <th key={i}>{column}</th>)}</tr></thead><tbody>{table.rows.map((row, r) => <tr key={r}>{row.map((value, c) => <td key={c}>{value}</td>)}</tr>)}</tbody></table></TableRegion></div>)}
      <h4>Limitations</h4><ul style={{ paddingLeft: 20, listStyle: "disc" }}>{study.limitations.map((limit, i) => <li key={i}>{limit}</li>)}</ul>
      <details><summary>Retained method, evidence and fingerprints</summary><p className="small">{record.integrity_verified ? "Stored artifact integrity verified." : "Artifact verification unavailable."} Integrity is not validation of judgment quality.</p><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: 420, overflow: "auto" }}>{JSON.stringify({ source_artifact: record.source_artifact, source_sha256: record.source_sha256, fingerprint: record.fingerprint, inputs: study.input_hashes, details: study.details }, null, 2)}</pre></details>
    </Section>;
  })}</div>;
}
