"use client";

import { useState, type SubmitEvent } from "react";
import { submitLookup } from "@/app/ask/actions";
import { AnswerCard } from "@/components/answer-card";
import type { Lookup } from "@/lib/api";

export function AskBox() {
  const [location, setLocation] = useState("");
  const [item, setItem] = useState("");
  const [loading, setLoading] = useState(false);
  const [lookup, setLookup] = useState<Lookup | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  async function handleSubmit(e: SubmitEvent<HTMLFormElement>) {
    e.preventDefault();
    setLoading(true);
    setLookup(null);
    setErrorMsg(null);

    const result = await submitLookup({ item, location }).catch(
      () => ({ ok: false }) as const,
    );

    setLoading(false);

    if (result.ok) {
      setLookup(result.lookup);
    } else {
      setErrorMsg("Something went wrong, please try again.");
    }
  }

  return (
    <div>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label
            htmlFor="ask-location"
            className="block text-sm font-medium text-gray-700"
          >
            City or ZIP
          </label>
          <input
            id="ask-location"
            type="text"
            value={location}
            onChange={(e) => setLocation(e.target.value)}
            placeholder="Colorado city or ZIP"
            maxLength={100}
            required
            className={[
              "mt-1 block w-full rounded-md border border-gray-300 px-3 py-2",
              "text-sm shadow-xs focus:border-blue-500 focus:outline-hidden",
              "focus:ring-1 focus:ring-blue-500",
            ].join(" ")}
          />
        </div>

        <div>
          <label
            htmlFor="ask-item"
            className="block text-sm font-medium text-gray-700"
          >
            Item
          </label>
          <input
            id="ask-item"
            type="text"
            value={item}
            onChange={(e) => setItem(e.target.value)}
            placeholder="e.g. aluminum can"
            maxLength={150}
            required
            className={[
              "mt-1 block w-full rounded-md border border-gray-300 px-3 py-2",
              "text-sm shadow-xs focus:border-blue-500 focus:outline-hidden",
              "focus:ring-1 focus:ring-blue-500",
            ].join(" ")}
          />
        </div>

        <button
          type="submit"
          disabled={loading}
          className={[
            "inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2",
            "text-sm font-medium text-white shadow-xs",
            "hover:bg-blue-700 focus:outline-hidden focus:ring-2",
            "focus:ring-blue-500 focus:ring-offset-2",
            "disabled:opacity-50 disabled:cursor-not-allowed",
          ].join(" ")}
        >
          {loading && <Spinner />}
          {loading ? "Checking..." : "Ask"}
        </button>
      </form>

      {errorMsg && (
        <p
          role="alert"
          className="mt-6 rounded-md bg-red-50 px-4 py-3 text-sm text-red-700"
        >
          {errorMsg}
        </p>
      )}

      {lookup && (
        <div className="mt-8">
          <AnswerCard lookup={lookup} />
        </div>
      )}
    </div>
  );
}

function Spinner() {
  return (
    <svg
      className="h-4 w-4 animate-spin"
      xmlns="http://www.w3.org/2000/svg"
      fill="none"
      viewBox="0 0 24 24"
      aria-hidden="true"
    >
      <circle
        className="opacity-25"
        cx="12"
        cy="12"
        r="10"
        stroke="currentColor"
        strokeWidth="4"
      />
      <path
        className="opacity-75"
        fill="currentColor"
        d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"
      />
    </svg>
  );
}
