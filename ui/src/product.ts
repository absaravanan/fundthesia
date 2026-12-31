/** Product vocabulary. Stable capability IDs and saved URLs are intentionally separate from labels. */
export const VIEW_NAMES: Record<string, string> = {
  feed: "Overview", entities: "Directory", reports: "Reports", watch: "Monitoring", chat: "Research",
  quality: "Quality & evaluation", portfolio: "Portfolio", benchmarking: "Trends", theses: "Theses",
};
/** Section names are product-owned and identical in every workspace. */
export function productViewName(capability: string, fallback?: string) {
  return VIEW_NAMES[capability] ?? fallback ?? readableName(capability);
}
const KNOWN_NAMES: Record<string, string> = {
  openai: "OpenAI", anthropic: "Anthropic", google_deepmind: "Google DeepMind", microsoft_ai: "Microsoft AI",
  nvidia_research: "NVIDIA Research", xai: "xAI", qwen: "Qwen", deepseek: "DeepSeek", thinking_machines: "Thinking Machines",
};
export function readableName(value: string) {
  const name = value.replace(/^[^:]+:/, "");
  return KNOWN_NAMES[name] ?? name.replaceAll("_", " ").replace(/\b\p{L}/gu, (c) => c.toUpperCase());
}
export const REPORT_NAMES: Record<string, string> = {
  note: "Briefing", digest: "Digest", book_review: "Portfolio review", thesis_review: "Thesis review",
  memo: "Research memo", radar: "Trend report", frontier: "Model comparison",
  investment_brief: "Investment meeting brief",
};
export function isSample(value: { id?: string; claim?: string; sample?: boolean }) {
  return value.sample === true || /^smp_/.test(value.id ?? "") || /^\[sample\]/i.test(value.claim ?? "");
}

/** Grouping is presentation metadata, not additional capability switches. */
export const RESEARCH_NAVIGATION = [
  { group: "Start", capability: "feed", path: "/intel", label: "Overview" },
  { group: "Start", capability: "chat", path: "/intel/ask", label: "Research" },
  { group: "Explore", capability: "entities", path: "/intel/entities", label: "Directory" },
  { group: "Explore", capability: "portfolio", path: "/intel/book", label: "Portfolio" },
  { group: "Explore", capability: "theses", path: "/intel/theses", label: "Theses" },
  { group: "Explore", capability: "benchmarking", path: "/intel/radar", label: "Trends" },
  { group: "Follow up", capability: "watch", path: "/intel/watch", label: "Monitoring" },
  { group: "Follow up", capability: null, path: "/intel/tasks", label: "Research tasks" },
  { group: "Outputs", capability: null, path: "/intel/drafts", label: "Drafts" },
  { group: "Outputs", capability: "reports", path: "/intel/reports", label: "Reports" },
] as const;

export const REPORT_PURPOSES: Record<string, string> = {
  note: "A concise briefing with supporting evidence.", digest: "A period summary of research developments.",
  book_review: "Review findings affecting selected holdings.", thesis_review: "Assess support and challenges to recorded theses.",
  memo: "A detailed investigation with supporting evidence.", radar: "Review patterns in collected evidence activity.",
  frontier: "Compare recorded model evaluations.", investment_brief: "A frozen meeting record from selected holdings and research.",
};
