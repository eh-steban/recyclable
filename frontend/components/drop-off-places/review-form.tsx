"use client";

import { useId, useState, useTransition } from "react";
import { reviewPlace } from "@/app/admin/drop-off/actions";
import { refusalMessage } from "@/components/batch-review/refusal-message";
import type { DropOffPlace, PlaceVerdict } from "@/lib/api";

const BUTTON =
  "rounded-sm border border-gray-400 px-3 py-1 text-sm hover:bg-gray-100 disabled:opacity-50";

export function ReviewForm({ place }: { place: DropOffPlace }) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const noteId = useId();

  function review(verdict: PlaceVerdict) {
    startTransition(async () => {
      const result = await reviewPlace(
        { name: place.name, mark: place.mark },
        verdict,
        note,
      );
      setError(result.ok ? null : refusalMessage(result));
    });
  }

  return (
    <div className="mt-3 flex flex-wrap items-center gap-2">
      <button
        type="button"
        disabled={pending}
        onClick={() => review("right")}
        className={BUTTON}
      >
        Looks right
      </button>
      <label htmlFor={noteId} className="ml-4 text-sm">
        What is wrong
      </label>
      <input
        id={noteId}
        value={note}
        maxLength={1000}
        onChange={(event) => setNote(event.target.value)}
        className="min-w-64 flex-1 rounded-sm border border-gray-400 px-2 py-1 text-sm"
      />
      <button
        type="button"
        disabled={pending}
        onClick={() => review("wrong")}
        className={BUTTON}
      >
        Mark wrong
      </button>
      {error && (
        <span role="alert" className="text-sm text-red-700">
          {error}
        </span>
      )}
    </div>
  );
}
