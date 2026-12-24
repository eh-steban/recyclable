"use client";

import { useId, useState, useTransition, type FormEvent } from "react";
import { approveCandidate } from "@/app/admin/ingestion/actions";
import { refusalMessage } from "@/components/batch-review/refusal-message";

function text(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value.trim() : "";
}

/** Registers the candidate as a source, as `sources register` does. */
export function ApproveCandidateForm({ candidateId }: { candidateId: string }) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const fieldId = useId();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const approval = {
      region: text(form, "region"),
      pages: text(form, "pages") || null,
      dropOff: form.has("dropOff"),
      inColumns: form.has("inColumns"),
    };
    startTransition(async () => {
      const result = await approveCandidate(candidateId, approval);
      setError(result.ok ? null : refusalMessage(result));
    });
  }

  return (
    <form onSubmit={submit} className="mt-2 flex flex-wrap items-end gap-2">
      <label className="text-sm" htmlFor={`${fieldId}-region`}>
        Region
      </label>
      <input
        id={`${fieldId}-region`}
        name="region"
        required
        className="rounded-sm border border-gray-400 px-1 text-sm"
      />
      <label className="text-sm" htmlFor={`${fieldId}-pages`}>
        Pages (PDF)
      </label>
      <input
        id={`${fieldId}-pages`}
        name="pages"
        placeholder="102-106"
        className="w-24 rounded-sm border border-gray-400 px-1 text-sm"
      />
      <label className="flex items-center gap-1 text-sm">
        <input type="checkbox" name="dropOff" />
        Drop-off site
      </label>
      <label className="flex items-center gap-1 text-sm">
        <input type="checkbox" name="inColumns" />
        Set in columns (PDF)
      </label>
      <button
        type="submit"
        disabled={pending}
        className="rounded-sm border border-gray-400 px-2 py-0.5 text-sm hover:bg-gray-100 disabled:opacity-50"
      >
        Approve candidate
      </button>
      {error && (
        <span role="alert" className="text-sm text-red-700">
          {error}
        </span>
      )}
    </form>
  );
}
