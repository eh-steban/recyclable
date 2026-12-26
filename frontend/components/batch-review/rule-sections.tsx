import type { RuleProposal } from "@/lib/api";
import { formatDay } from "@/lib/format/dates";
import { approveRule, rejectRule } from "@/app/admin/ingestion/actions";
import { ChangeNote } from "./changes";
import { JevRead } from "./jev-read";
import { ReviewButton } from "./review-button";
import { Section, SourceLink } from "./section";

const UNDECIDED = new Set(["pending", "failed"]);

interface RuleSectionsProps {
  batchId: string;
  batchPending: boolean;
  /** The unchanged rules are left out, so an empty list says so. */
  changedOnly: boolean;
  rules: RuleProposal[];
  dropped: RuleProposal[];
}

/** Failed rules first, then the rest, then the dropped ones (AC-55, AC-56). */
export function RuleSections({
  batchId,
  batchPending,
  changedOnly,
  rules,
  dropped,
}: RuleSectionsProps) {
  const failed = rules.filter((r) => r.state === "failed");
  const rest = rules.filter((r) => r.state !== "failed");
  const controls = (rule: RuleProposal) =>
    batchPending && UNDECIDED.has(rule.state) ? (
      <>
        <ReviewButton
          label="Approve rule alone"
          step={approveRule.bind(null, batchId, rule.id)}
        />
        <ReviewButton
          label="Reject rule"
          step={rejectRule.bind(null, batchId, rule.id)}
        />
      </>
    ) : null;

  return (
    <>
      <Section
        title={changedOnly ? "Failed rules, changed only" : "Failed rules"}
        isEmpty={failed.length === 0}
      >
        <ul>
          {failed.map((rule) => (
            <RuleItem key={rule.id} rule={rule} control={controls(rule)} />
          ))}
        </ul>
      </Section>
      <Section
        title={changedOnly ? "Rules, changed only" : "Rules"}
        isEmpty={rest.length === 0}
      >
        <ul>
          {rest.map((rule) => (
            <RuleItem key={rule.id} rule={rule} control={controls(rule)} />
          ))}
        </ul>
      </Section>
      <Section title="Dropped rules" isEmpty={dropped.length === 0}>
        <p className="mb-2 text-sm text-gray-600">
          Close to no passage of the source; these never become current.
        </p>
        <ul>
          {dropped.map((rule) => (
            <RuleItem key={rule.id} rule={rule} control={null} />
          ))}
        </ul>
      </Section>
    </>
  );
}

/** The model's wording; folded away when it only lists the quote with others. */
function Wording({ rule }: { rule: RuleProposal }) {
  const listed = rule.sourceWording.split(",").map((part) => part.trim());
  if (rule.quote && listed.includes(rule.quote)) {
    return (
      <details className="text-sm text-gray-600">
        <summary>Full line</summary>
        {rule.sourceWording}
      </details>
    );
  }
  return (
    <p className="text-sm text-gray-600">
      Source wording: {rule.sourceWording}
    </p>
  );
}

export function RuleItem({
  rule,
  control,
}: {
  rule: RuleProposal;
  control: React.ReactNode;
}) {
  return (
    <li className="border-b border-gray-200 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{rule.material}</span>
        {rule.qualifier && (
          <span className="text-sm text-gray-700">
            qualifier: {rule.qualifier}
          </span>
        )}
        <span className="text-sm text-gray-500">
          {rule.materialSlug
            ? `linked to ${rule.materialSlug}`
            : "new material"}
        </span>
        <span className="text-sm">
          {rule.acceptedStatus}, {rule.disposition}
        </span>
        <span className="text-sm text-gray-500">state: {rule.state}</span>
        {control}
      </div>
      {rule.change && <ChangeNote change={rule.change} />}
      {rule.sourceWording !== rule.quote && <Wording rule={rule} />}
      {rule.quote && (
        <blockquote className="my-1 border-l-2 border-gray-300 pl-2 text-sm">
          {rule.quote}
        </blockquote>
      )}
      <SourceLink url={rule.sourceUrl} />
      {rule.effectiveFrom && (
        <p className="text-sm">
          Effective from {formatDay(rule.effectiveFrom)}
        </p>
      )}
      {rule.replacesRuleId && (
        <p className="text-sm text-amber-800">
          Replaces a current rule ({rule.replacesRuleId})
        </p>
      )}
      {rule.steps.length > 0 && (
        <ol className="ml-5 list-decimal text-sm">
          {rule.steps.map((step, i) => (
            <li key={i}>
              {step.statedSupport}
              {step.quote ? (
                <q className="ml-1 text-gray-600">{step.quote}</q>
              ) : (
                <strong className="ml-1 text-red-700">
                  not found on the page
                </strong>
              )}
              {step.sourceUrl && (
                <span className="ml-1 text-gray-600">
                  (from another page:{" "}
                  <span className="break-all">{step.sourceUrl}</span>)
                </span>
              )}
            </li>
          ))}
        </ol>
      )}
      {rule.state !== "dropped" && <JevRead read={rule.jevRead} />}
      {rule.jevFailures > 0 && (
        <p className="text-sm text-red-700">
          Jev failed it {rule.jevFailures} time(s)
        </p>
      )}
    </li>
  );
}
