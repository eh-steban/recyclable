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
  candidate_not_listed: "This candidate is no longer listed. Reload the page.",
  place_changed: "This place's details changed. Reload the page.",
  registration_refused: "Registering this candidate was refused.",
  invalid_registration: "The backend refused this region or page range.",
  invalid_input: "The backend refused these fields. Check them and try again.",
  network_error: "Could not reach the backend. Try again.",
  internal_error: "The backend failed. Try again.",
};

/** Codes whose `detail` names the conflict or the bad field. */
const DETAILED: ReadonlySet<Refusal["error"]> = new Set([
  "approval_conflict",
  "registration_refused",
  "invalid_registration",
]);

export function refusalMessage(refusal: Refusal): string {
  if (DETAILED.has(refusal.error) && refusal.detail) {
    return refusal.detail;
  }
  return MESSAGES[refusal.error];
}
