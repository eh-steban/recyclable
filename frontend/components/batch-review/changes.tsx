import Link from "next/link";
import type {
  BatchReview,
  ComparedWith,
  PreviousRule,
  RuleChange,
} from "@/lib/api";
import { formatDay, formatInstant } from "@/lib/format/dates";
import { Section } from "./section";

interface ChangesBannerProps {
  batch: BatchReview;
  comparedWith: ComparedWith;
  changedOnly: boolean;
}

/** Says what is hidden, since approving the batch approves that too. */
export function ChangesBanner({
  batch,
  comparedWith,
  changedOnly,
}: ChangesBannerProps) {
  const rules = batch.rules.filter((r) => r.change !== null).length;
  const aliases = batch.aliases.filter((a) => a.changed).length;
  const hiddenFlagged = batch.rules.filter(
    (r) => r.change === null && r.state === "failed",
  ).length;
  const hiddenRejected = batch.aliases.filter(
    (a) => !a.changed && a.state === "jev_rejected",
  ).length;
  const page = `/admin/ingestion/${batch.id}`;
  return (
    <div className="mt-4 rounded-sm border border-blue-200 bg-blue-50 p-3 text-sm">
      <p>
        {rules} of {batch.rules.length} rules and {aliases} of{" "}
        {batch.aliases.length} aliases are new or changed since the run of{" "}
        {formatInstant(comparedWith.startedAt)}.
      </p>
      {comparedWith.state !== "approved" && (
        <p className="font-medium text-amber-800">
          That run was never approved. If you did not read it, show everything:
          its own changes are not marked here.
        </p>
      )}
      {changedOnly ? (
        <p>
          The unchanged ones are hidden
          {hiddenFlagged > 0 &&
            `, ${hiddenFlagged} of them flagged by Jev in both runs`}
          {hiddenRejected > 0 &&
            `, ${hiddenRejected} of them ${hiddenRejected === 1 ? "a name" : "names"} Jev rejected`}
          .
          {batch.state === "pending" &&
            ` Approving the batch approves them too${hiddenRejected > 0 ? ", but not the names Jev rejected" : ""}.`}{" "}
          <Link href={`${page}?show=all`} className="text-blue-700 underline">
            Show everything
          </Link>
        </p>
      ) : (
        <Link href={page} className="text-blue-700 underline">
          Show only what changed
        </Link>
      )}
    </div>
  );
}

export function ChangeNote({ change }: { change: RuleChange }) {
  const { previous } = change;
  if (!previous) {
    return <p className="text-sm text-amber-800">New rule</p>;
  }
  return (
    <ul className="my-1 text-sm text-amber-800">
      {change.differences.map((difference) => (
        <li key={difference}>{describe(difference, previous)}</li>
      ))}
    </ul>
  );
}

function describe(difference: string, previous: PreviousRule): string {
  switch (difference) {
    case "name":
      return `Name was: ${nameOf(previous)}`;
    case "answer":
      return `Answer was: ${previous.acceptedStatus}, ${previous.disposition}`;
    case "effective_from":
      return previous.effectiveFrom
        ? `Effective date was: ${formatDay(previous.effectiveFrom)}`
        : "Effective date was: none";
    case "steps":
      return previous.steps.length > 0
        ? `Steps were: ${previous.steps.map((s) => s.quote ?? s.statedSupport).join(" / ")}`
        : "Steps were: none";
    case "quote":
      return `Quote was: ${previous.quote ?? "none"}`;
    case "flagged":
      return "Flagged by Jev this time, not last time";
    case "link":
      return "Its link to a stored material changed since last time";
    case "replaces":
      return "The current rule it replaces, if any, changed since last time";
    case "approved_before":
      return "You approved this before; its live rule has since been retired or corrected";
    case "rejected_before":
      return "You rejected this rule last time";
    default:
      return `Changed: ${difference}`;
  }
}

function nameOf(rule: PreviousRule): string {
  return rule.qualifier
    ? `${rule.material} (${rule.qualifier})`
    : rule.material;
}

export function GoneSection({ rules }: { rules: PreviousRule[] }) {
  return (
    <Section title="Rules no longer proposed" isEmpty={rules.length === 0}>
      <p className="mb-2 text-sm text-gray-600">
        In the previous run only. Some may be merged into another rule or
        renamed.
      </p>
      <ul>
        {rules.map((rule, i) => (
          <li key={i} className="border-b border-gray-200 py-3 text-sm">
            <span className="font-medium">{nameOf(rule)}</span>{" "}
            {rule.acceptedStatus}, {rule.disposition}
            {rule.quote && (
              <blockquote className="my-1 border-l-2 border-gray-300 pl-2">
                {rule.quote}
              </blockquote>
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}
