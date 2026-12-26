"use client";

import Link from "next/link";
import { useId, useState, useTransition, type FormEvent } from "react";
import type { BatchReview, LiveRule, RuleCorrection } from "@/lib/api";
import {
  approveRule,
  proposeCorrection,
  rejectRule,
} from "@/app/admin/ingestion/actions";
import { refusalMessage } from "@/components/batch-review/refusal-message";
import { ReviewButton } from "@/components/batch-review/review-button";
import { RuleItem } from "@/components/batch-review/rule-sections";

const ACCEPTED_STATUSES: readonly RuleCorrection["acceptedStatus"][] = [
  "accepted",
  "rejected",
  "conditional",
  "unknown",
];

const DISPOSITIONS: readonly RuleCorrection["disposition"][] = [
  "curbside_recycle",
  "dropoff",
  "compost",
  "landfill",
  "hazardous_waste",
  "donate",
  "unknown",
];

const BUTTON =
  "rounded-sm border border-gray-400 px-2 py-0.5 hover:bg-gray-100 " +
  "disabled:opacity-50";

function known<T extends string>(
  options: readonly T[],
  value: string,
): T | null {
  return options.find((o) => o === value) ?? null;
}

function oneOf<T extends string>(options: readonly T[], value: string): T {
  const found = known(options, value);
  if (found === null) throw new Error(`not one of the choices: ${value}`);
  return found;
}

function text(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value.trim() : "";
}

function readCorrection(form: FormData): RuleCorrection {
  return {
    acceptedStatus: oneOf(ACCEPTED_STATUSES, text(form, "acceptedStatus")),
    disposition: oneOf(DISPOSITIONS, text(form, "disposition")),
    qualifier: text(form, "qualifier") || null,
    effectiveFrom: text(form, "effectiveFrom") || null,
    steps: text(form, "steps")
      .split("\n")
      .map((s) => s.trim())
      .filter((s) => s !== ""),
    statedSupport: text(form, "statedSupport"),
  };
}

/** Anchored and read by Jev before the owner approves it (AC-85 to AC-87). */
export function CorrectionForm({ rule }: { rule: LiveRule }) {
  const [open, setOpen] = useState(false);
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const [proposed, setProposed] = useState<BatchReview | null>(null);
  const fieldId = useId();

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className={`mt-2 text-sm ${BUTTON}`}
      >
        Correct rule
      </button>
    );
  }

  if (proposed) {
    return <ProposedCorrection batch={proposed} />;
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const correction = readCorrection(new FormData(event.currentTarget));
    startTransition(async () => {
      const result = await proposeCorrection(rule.id, correction);
      if (result.ok) {
        setError(null);
        setProposed(result.batch);
      } else {
        setError(refusalMessage(result));
      }
    });
  }

  const id = (name: string) => `${fieldId}-${name}`;
  return (
    <form
      aria-label={`Correct ${rule.material}`}
      onSubmit={submit}
      className="mt-2 grid max-w-xl gap-2 border border-gray-300 p-3 text-sm"
    >
      <label htmlFor={id("accepted")}>Accepted status</label>
      <select
        id={id("accepted")}
        name="acceptedStatus"
        defaultValue={known(ACCEPTED_STATUSES, rule.acceptedStatus) ?? ""}
        required
        className="border border-gray-400"
      >
        <option value="" disabled>
          choose
        </option>
        {ACCEPTED_STATUSES.map((s) => (
          <option key={s} value={s}>
            {s}
          </option>
        ))}
      </select>
      <label htmlFor={id("disposition")}>Disposition</label>
      <select
        id={id("disposition")}
        name="disposition"
        defaultValue={known(DISPOSITIONS, rule.disposition) ?? ""}
        required
        className="border border-gray-400"
      >
        <option value="" disabled>
          choose
        </option>
        {DISPOSITIONS.map((d) => (
          <option key={d} value={d}>
            {d}
          </option>
        ))}
      </select>
      <label htmlFor={id("qualifier")}>Qualifier</label>
      <input
        id={id("qualifier")}
        name="qualifier"
        defaultValue={rule.qualifier ?? ""}
        className="border border-gray-400 px-1"
      />
      <label htmlFor={id("effective")}>Effective from</label>
      <input
        id={id("effective")}
        name="effectiveFrom"
        type="date"
        defaultValue={rule.effectiveFrom ?? ""}
        className="border border-gray-400 px-1"
      />
      <label htmlFor={id("steps")}>Steps, one per line</label>
      <textarea
        id={id("steps")}
        name="steps"
        rows={3}
        defaultValue={rule.steps.join("\n")}
        className="border border-gray-400 px-1"
      />
      <label htmlFor={id("support")}>Stated support</label>
      <textarea
        id={id("support")}
        name="statedSupport"
        rows={3}
        required
        className="border border-gray-400 px-1"
      />
      <div className="flex items-center gap-2">
        <button type="submit" disabled={pending} className={BUTTON}>
          Propose correction
        </button>
        <button
          type="button"
          onClick={() => setOpen(false)}
          className="text-gray-600 hover:underline"
        >
          Cancel
        </button>
      </div>
      {error && (
        <p role="alert" className="text-red-700">
          {error}
        </p>
      )}
    </form>
  );
}

function ProposedCorrection({ batch }: { batch: BatchReview }) {
  const headingId = useId();
  const proposal = batch.rules[0];
  return (
    <section
      aria-labelledby={headingId}
      className="mt-2 border border-amber-300 p-3"
    >
      <h3 id={headingId} className="font-semibold">
        Proposed correction
      </h3>
      <Link
        href={`/admin/ingestion/${batch.id}`}
        className="text-sm text-blue-700 hover:underline"
      >
        Its correction batch
      </Link>
      {proposal ? (
        <ul>
          <RuleItem
            rule={proposal}
            control={
              <>
                <ReviewButton
                  label="Approve correction"
                  step={approveRule.bind(null, batch.id, proposal.id)}
                />
                <ReviewButton
                  label="Reject correction"
                  step={rejectRule.bind(null, batch.id, proposal.id)}
                />
              </>
            }
          />
        </ul>
      ) : (
        <p className="text-sm text-red-700">
          The correction batch holds no rule. Open the batch to check it.
        </p>
      )}
    </section>
  );
}
