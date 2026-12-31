import { ResourceManager } from "../../components/ResourceManager";
import { useApp } from "../../context";
import { viewLabel } from "../../workspace";
import { Link } from "react-router";
import { Empty, Loading, PageHead } from "../../components/ui";
import { arr, day, obj, shortId } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { AssumptionFundFilter, AssumptionSummary, type ThesisInvestmentReview } from "../../components/investments/AssumptionReviewPanel";

export interface ThesisT {
  id: string; title?: string; stance?: string; conviction?: string; pillars?: { id?: string; text?: string; falsifier?: string }[];
  about?: unknown; score_4w?: { up?: number; down?: number; flat?: number } | null; score_12w?: { up?: number; down?: number; flat?: number } | null;
  last_weakened?: string | null;
  investment_review?: ThesisInvestmentReview | null;
}

export function Score({ s, label }: { s?: { up?: number; down?: number; flat?: number; unknown?: number } | null; label: string }) {
  const o = obj(s) as { up?: number; down?: number; flat?: number; unknown?: number };
  return (
    <span className="small" title={`${label} evidence activity: ${o.up ?? 0} strengthened, ${o.down ?? 0} weakened, ${o.flat ?? 0} neutral, ${o.unknown ?? 0} unclassified`}>
      <span className="label">{label} evidence activity</span>{" "}
      <span style={{ color: "var(--agent)" }}>▲{o.up ?? 0}</span>{" "}
      <span style={{ color: "var(--bear)" }}>▼{o.down ?? 0}</span>{" "}
      <span className="muted">–{o.flat ?? 0}</span>
      {!!o.unknown && <span className="muted"> · Unknown {o.unknown}</span>}
    </span>
  );
}

const CONV: Record<string, string> = { H: "high", M: "medium", L: "low" };

export default function Theses() {
  const { configuration } = useApp();
  const [fund] = useQueryParam("fund");
  const portfolio = configuration?.navigation.some(view => view.capability === "portfolio");
  const { data, error } = useApi<ThesisT[]>(`/intel/theses${portfolio && fund ? `?fund=${encodeURIComponent(fund)}` : ""}`);
  if (!data) return <Loading error={error} />;
  const list = arr<ThesisT>(data);
  return (
    <div>
      <PageHead title={viewLabel(configuration, "theses", "Theses")} sub="See which arguments recent evidence supports or challenges. Counts show evidence activity, not the probability that a thesis is correct." />
      <ResourceManager resource="theses" label="thesis" />
      {portfolio && <AssumptionFundFilter />}
      {list.length === 0 && <Empty>No theses registered.</Empty>}
      {list.map((t) => (
        <article key={t.id} className="panel thesis-card">
          <div className="thesis-card-heading">
            <div className="row">
              <Link to={`/intel/theses/${encodeURIComponent(shortId(t.id))}${fund && portfolio ? `?fund=${encodeURIComponent(fund)}` : ""}`} style={{ fontWeight: 600, fontSize: 16 }}>{t.title ?? t.id}</Link>
              <span className="mono small muted">{shortId(t.id)}</span>
              {t.stance && <span className="badge">{t.stance}</span>}
              {t.conviction && <span className="badge">conviction {CONV[t.conviction] ?? t.conviction}</span>}
            </div>
            <div className="row" style={{ gap: 14 }}>
              <Score s={t.score_4w} label="4w" />
              <Score s={t.score_12w} label="12w" />
              <span className="small muted">last challenge in 12w {t.last_weakened ? day(t.last_weakened) : "not recorded"}</span>
            </div>
          </div>
          {t.investment_review && <AssumptionSummary review={t.investment_review} thesisId={t.id} />}
          <ol className="small" style={{ margin: "8px 0 0", paddingLeft: 20 }}>
            {arr<NonNullable<ThesisT["pillars"]>[number]>(t.pillars).map((p, k) => (
              <li key={p.id ?? k}>{p.text}{p.falsifier && <span className="muted"> · Would be disproved by: {p.falsifier}</span>}</li>
            ))}
          </ol>
        </article>
      ))}
    </div>
  );
}
