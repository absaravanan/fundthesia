import { Link } from "react-router";
import { Empty, Loading, PageHead } from "../../components/ui";
import { useApi } from "../../hooks";
import { readableName } from "../../product";
export default function Memory() {
  const { data, error } = useApi<{ lessons: { type: string; ticker: string; lesson: string; settled_at: string }[] }>("/admin/memory");
  return <><PageHead title="Research lessons" sub="Recorded lessons from resolved forecasts. Personal preferences are available from your account menu." />
    <p className="permission-notice">These lessons come from resolved forecasts and retain their research history. <Link to="/intel/reports/corrections">Review research corrections →</Link> · <Link to="/admin/wiki">Create or edit shared research notes →</Link></p>
    {!data ? <Loading error={error} /> : data.lessons.length ? data.lessons.map((lesson, i) => <article key={i} className="panel"><p className="small muted">{lesson.settled_at} · {lesson.ticker} · {readableName(lesson.type)}</p><p>{lesson.lesson}</p></article>) : <Empty>No lessons from resolved forecasts yet.</Empty>}
  </>;
}
