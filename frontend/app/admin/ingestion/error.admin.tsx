"use client";

import { useEffect } from "react";

export default function AdminIngestionError({
  error,
  retry,
}: {
  error: unknown;
  retry: () => void;
}) {
  useEffect(() => {
    console.error("admin ingestion: render failed", {
      message: error instanceof Error ? error.message : String(error),
    });
  }, [error]);

  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <p role="alert" className="text-red-700">
        Could not load the batches. Is the backend running with ADMIN_ENABLED?
      </p>
      <button
        type="button"
        onClick={() => retry()}
        className="mt-3 rounded-sm border border-gray-400 px-2 py-0.5 text-sm"
      >
        Try again
      </button>
    </div>
  );
}
