import { useEffect, useRef, useState } from "react";
import { day, num, toDate } from "../../format";

export interface Pt { x: string | number; y: number | null | undefined; estimate?: boolean; confirmed?: boolean; label?: string }
export interface Series { name: string; points: Pt[]; color?: string }

const COLORS = ["var(--invest)", "var(--ai)", "var(--agent)", "var(--bear)", "var(--muted)"];

/** The one chart pattern: reported points solid, estimates hollow, confirmed estimates ringed. */
export function LineChart({ series, height = 170, unit, title }: { series: Series[]; height?: number; unit?: string; title?: string }) {
  const ref = useRef<HTMLElement>(null);
  const [width, setWidth] = useState(600);
  const W = width, H = height, L = 48, R = 12, T = 12, B = 28;
  const all = series.flatMap((s) => s.points.filter((p) => p.y != null && !isNaN(Number(p.y))));
  const hasPoints = all.length > 0;
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const measure = () => setWidth(Math.max(240, Math.round(element.clientWidth) || 600));
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [hasPoints]);
  if (!all.length) return <div className="small muted">No data points.</div>;
  const xs = all.map((p) => p.x);
  const asDate = xs.every((x) => typeof x === "string" && toDate(x));
  const xv = (x: string | number) => (asDate ? toDate(x)!.getTime() : typeof x === "number" ? x : xs.indexOf(x));
  const xVals = all.map((p) => xv(p.x));
  const x0 = Math.min(...xVals), x1 = Math.max(...xVals);
  const ys = all.map((p) => Number(p.y));
  let y0 = Math.min(...ys), y1 = Math.max(...ys);
  if (y0 === y1) { y0 -= 1; y1 += 1; }
  const pad = (y1 - y0) * 0.08; y0 -= pad; y1 += pad;
  const sx = (x: number) => L + (x1 === x0 ? (W - L - R) / 2 : ((x - x0) / (x1 - x0)) * (W - L - R));
  const sy = (y: number) => T + (1 - (y - y0) / (y1 - y0)) * (H - T - B);
  const ticks = [y0 + pad, (y0 + y1) / 2, y1 - pad];
  const spansYears = asDate && new Date(x0).getFullYear() !== new Date(x1).getFullYear();
  const fmtX = (x: number) => (asDate ? spansYears ? day(new Date(x)) : day(new Date(x)).replace(/ \d{4}$/, "") : String(x));
  return (
    <figure ref={ref} className="chart line-chart" style={{ margin: 0 }}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title ?? series.map((s) => s.name).join(", ")}>
        {ticks.map((t, i) => (
          <g key={i}>
            <line x1={L} x2={W - R} y1={sy(t)} y2={sy(t)} stroke="var(--line)" strokeWidth={1} />
            <text x={L - 6} y={sy(t) + 4} textAnchor="end" fontSize={11} fill="var(--muted)" fontFamily="inherit">{num(t, Math.abs(t) < 10 ? 1 : 0)}</text>
          </g>
        ))}
        <text x={L} y={H - 6} fontSize={11} fill="var(--muted)" fontFamily="inherit">{fmtX(x0)}</text>
        <text x={W - R} y={H - 6} textAnchor="end" fontSize={11} fill="var(--muted)" fontFamily="inherit">{fmtX(x1)}</text>
        {series.map((s, si) => {
          const c = s.color ?? COLORS[si % COLORS.length];
          const pts = s.points.filter((p) => p.y != null && !isNaN(Number(p.y))).sort((a, b) => xv(a.x) - xv(b.x));
          const d = pts.map((p, i) => `${i ? "L" : "M"}${sx(xv(p.x)).toFixed(1)},${sy(Number(p.y)).toFixed(1)}`).join(" ");
          return (
            <g key={s.name}>
              <path d={d} fill="none" stroke={c} strokeWidth={1.5} />
              {pts.map((p, i) => (
                <g key={i}>
                  {p.confirmed && <circle cx={sx(xv(p.x))} cy={sy(Number(p.y))} r={7} fill="none" stroke="var(--agent)" strokeWidth={1} />}
                  <circle cx={sx(xv(p.x))} cy={sy(Number(p.y))} r={3.5} fill={p.estimate ? "var(--panel)" : c} stroke={c} strokeWidth={1.5}
                    data-kind={p.estimate ? "estimate" : "reported"}>
                    <title>{`${s.name}: ${num(p.y, 2)}${unit ? ` ${unit}` : ""} · ${asDate ? day(p.x) : p.x} · ${p.estimate ? "estimate" : "reported"}${p.confirmed ? " (later confirmed)" : ""}${p.label ? ` · ${p.label}` : ""}`}</title>
                  </circle>
                </g>
              ))}
            </g>
          );
        })}
      </svg>
      <figcaption className="small muted row" style={{ gap: 12 }}>
        {series.length > 1 && series.map((s, si) => <span key={s.name}><span style={{ color: s.color ?? COLORS[si % COLORS.length] }}>━</span> {s.name}</span>)}
        <span>● reported</span><span>○ estimate</span><span>◎ estimate later confirmed</span>{unit && <span>unit: {unit}</span>}
      </figcaption>
    </figure>
  );
}
