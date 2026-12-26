"use client";

import { useState, useTransition, type FormEvent } from "react";
import { approveBatch } from "@/app/admin/ingestion/actions";
import { refusalMessage } from "./refusal-message";

interface ApproveBatchFormProps {
  /** The analogy checkboxes join this form through their `form` attribute. */
  id: string;
  batchId: string;
}

export function ApproveBatchForm({ id, batchId }: ApproveBatchFormProps) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const analogies = new FormData(event.currentTarget)
      .getAll("analogies")
      .map(String);
    startTransition(async () => {
      const result = await approveBatch(batchId, analogies);
      setError(result.ok ? null : refusalMessage(result));
    });
  }

  return (
    <form id={id} onSubmit={submit} className="inline-flex items-center gap-2">
      <button
        type="submit"
        disabled={pending}
        className="rounded-sm border border-gray-400 px-2 py-0.5 text-sm hover:bg-gray-100 disabled:opacity-50"
      >
        Approve batch
      </button>
      {error && (
        <span role="alert" className="text-sm text-red-700">
          {error}
        </span>
      )}
    </form>
  );
}
