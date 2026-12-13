"use client";

import { useState, useTransition } from "react";
import type { ReviewResult } from "@/lib/api";

type Refusal = Extract<ReviewResult, { ok: false }>;

interface ReviewButtonProps {
  label: string;
  /** A Server Action bound to its ids. */
  step: () => Promise<ReviewResult>;
}

const MESSAGES: Record<Refusal["error"], string> = {
  not_found: "Not found. Reload the page.",
  batch_wrong_state:
    "This batch's state no longer allows this. Reload the page.",
  run_not_finished: "The run has not finished yet.",
  alias_not_rejected: "Jev did not reject this alias.",
  approval_conflict: "Approval would leave two current rules.",
  network_error: "Could not reach the backend. Try again.",
  internal_error: "The backend failed. Try again.",
};

function refusalMessage(refusal: Refusal): string {
  if (refusal.error === "approval_conflict" && refusal.detail) {
    return refusal.detail;
  }
  return MESSAGES[refusal.error];
}

export function ReviewButton({ label, step }: ReviewButtonProps) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  function run() {
    startTransition(async () => {
      const result = await step();
      setError(result.ok ? null : refusalMessage(result));
    });
  }

  return (
    <span className="inline-flex items-center gap-2">
      <button
        type="button"
        onClick={run}
        disabled={pending}
        className="rounded-sm border border-gray-400 px-2 py-0.5 text-sm hover:bg-gray-100 disabled:opacity-50"
      >
        {label}
      </button>
      {error && (
        <span role="alert" className="text-sm text-red-700">
          {error}
        </span>
      )}
    </span>
  );
}
