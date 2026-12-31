import { api, ApiError } from "../../api";
import { obj } from "../../format";

export const DOWN_REASONS: [string, string][] = [
  ["not_material", "Not material"], ["wrong", "Factually wrong"], ["already_known", "Already known / late"],
  ["duplicate", "Duplicate"], ["not_relevant", "Not relevant to us"], ["bad_exposure", "Wrong ticker / exposure"],
];

export function sendFeedback(id: string, audience: string, vote: 1 | -1, reason?: string) {
  return api.post(`/intel/insights/${encodeURIComponent(id)}/feedback`, { vote, reason, audience });
}

export function sendMute(id: string, audience: string, mute: string) {
  return api.post(`/intel/insights/${encodeURIComponent(id)}/feedback`, { vote: -1, action: "muted", mute, audience, reason: "muted" });
}

export function createWatch(text: string, kind: string, insight_id?: string, due_at?: string) {
  return api.post<{ id?: string }>("/intel/watch", { text, kind, insight_id, due_at });
}

export type DeepDiveResult = { task_id?: string; run_id?: string } | { needs_approval: Record<string, unknown> };

/** POST /deep-dive; a 409 with `needs_approval` returns the approval detail so the caller can show a confirm card. */
export async function requestDeepDive(body: { insight_id?: string; question?: string }, approved = false, approvalToken?: string): Promise<DeepDiveResult> {
  try {
    return await api.post("/intel/deep-dive", { ...body, approved, approval_token: approvalToken });
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) {
      const d = obj(obj(e.body).detail);
      if (d.needs_approval) return { needs_approval: d };
    }
    throw e;
  }
}
