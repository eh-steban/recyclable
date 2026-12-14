import type { ReviewResult } from "@/lib/api";

type Refusal = Extract<ReviewResult, { ok: false }>;

const MESSAGES: Record<Refusal["error"], string> = {
  not_found: "Not found. Reload the page.",
  batch_wrong_state:
    "This batch's state no longer allows this. Reload the page.",
  run_not_finished: "The run has not finished yet.",
  alias_not_rejected: "Jev did not reject this alias.",
  rule_not_pending: "This rule has already been decided. Reload the page.",
  rule_not_current: "This rule is no longer current. Reload the page.",
  approval_conflict: "Approval would leave two current rules.",
  not_anchored:
    "No passage of the source is close to this support. Nothing was stored.",
  jev_unavailable: "Jev did not answer. Nothing was stored. Try again.",
  invalid_input: "The backend refused these fields. Check them and try again.",
  network_error: "Could not reach the backend. Try again.",
  internal_error: "The backend failed. Try again.",
};

export function refusalMessage(refusal: Refusal): string {
  if (refusal.error === "approval_conflict" && refusal.detail) {
    return refusal.detail;
  }
  return MESSAGES[refusal.error];
}
