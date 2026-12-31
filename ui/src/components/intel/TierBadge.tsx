const SHORT: Record<string, string> = { critical: "c", high: "h", medium: "m", low: "l" };

/** Tier label is always shown as text, never colour alone. */
export function TierBadge({ tier }: { tier?: string | null }) {
  const t = String(tier ?? "low").toLowerCase();
  return <span className={`tier tier-${SHORT[t] ?? "l"}`} title={`Research priority: ${t}. Priority does not describe evidence confidence.`}>{t}</span>;
}

const BADGE_HELP: Record<string, string> = {
  HISTORICAL: "Produced in a historical research run. This does not establish live detection at the event date.",
  NEW: "First time this story was seen", RISING: "More sources are picking this up",
  CAVEATED: "Some fields failed verification and are marked", CONTESTED: "Bull and bear disagree; see the debate",
  UPDATE: "Revision of an earlier insight", CORRECTION: "Corrects an earlier insight", RETRACTION: "Retracts an earlier insight",
};
const BADGE_LABEL: Record<string, string> = { HISTORICAL: "Historical research", NEW: "Newly recorded", RISING: "Growing source coverage", CAVEATED: "Some claims unverified", CONTESTED: "Analysis disagrees" };
const BADGE_ICON: Record<string, string> = { NEW: "●", RISING: "↗", CAVEATED: "!", CONTESTED: "⇅", UPDATE: "↻", CORRECTION: "✎", RETRACTION: "✕" };

export function InsightBadge({ b }: { b: string }) {
  const k = String(b).toUpperCase();
  return <span className={`badge b-${k.toLowerCase()}`} title={BADGE_HELP[k]}>{BADGE_ICON[k] ? `${BADGE_ICON[k]} ` : ""}{BADGE_LABEL[k] ?? k}</span>;
}
