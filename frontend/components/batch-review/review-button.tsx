"use client";

import { useState, useTransition } from "react";
import type { ReviewResult } from "@/lib/api";
import { refusalMessage } from "./refusal-message";

interface ReviewButtonProps {
  label: string;
  /** A Server Action bound to its ids. */
  step: () => Promise<ReviewResult>;
  /** Asked before a step that cannot be undone. */
  confirm?: string;
}

export function ReviewButton({ label, step, confirm }: ReviewButtonProps) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  function run() {
    if (confirm && !window.confirm(confirm)) return;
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
