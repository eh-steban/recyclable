import { useId } from "react";
import type { LiveRule, LiveRules as LiveRulesValue } from "@/lib/api";
import { formatDay } from "@/lib/format/dates";
import { retireRule } from "@/app/admin/ingestion/actions";
import { ReviewButton } from "@/components/batch-review/review-button";
import { SourceLink } from "@/components/batch-review/section";
import { CorrectionForm } from "./correction-form";

interface LiveRulesProps {
  slug: string;
  live: LiveRulesValue;
}

export function LiveRules({ slug, live }: LiveRulesProps) {
  return (
    <article>
      <h1 className="text-xl font-semibold">Live rules: {live.place}</h1>
      {live.rules.length === 0 ? (
        <p className="mt-4 text-sm text-gray-500">No current rules.</p>
      ) : (
        <ul className="mt-4">
          {live.rules.map((rule) => (
            <LiveRuleItem key={rule.id} slug={slug} rule={rule} />
          ))}
        </ul>
      )}
    </article>
  );
}

function LiveRuleItem({ slug, rule }: { slug: string; rule: LiveRule }) {
  const materialId = useId();
  return (
    <li aria-labelledby={materialId} className="border-b border-gray-200 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span id={materialId} className="font-medium">
          {rule.material}
        </span>
        {rule.qualifier && (
          <span className="text-sm text-gray-700">
            qualifier: {rule.qualifier}
          </span>
        )}
        <span className="text-sm">
          {rule.acceptedStatus}, {rule.disposition}
        </span>
        {rule.confidence === "low" && (
          <span className="rounded-sm bg-amber-100 px-1 text-sm text-amber-800">
            low confidence
          </span>
        )}
        {rule.extractionId === null && (
          <span className="text-sm text-gray-500">hand-seeded</span>
        )}
        <ReviewButton
          label="Retire rule"
          step={retireRule.bind(null, slug, rule.id)}
          confirm={`Retire the ${rule.material} rule? It stops being served at once.`}
        />
      </div>
      <blockquote className="my-1 border-l-2 border-gray-300 pl-2 text-sm">
        {rule.quote}
      </blockquote>
      <SourceLink url={rule.sourceUrl} />
      {rule.effectiveFrom && (
        <p className="text-sm">
          Effective from {formatDay(rule.effectiveFrom)}
        </p>
      )}
      {rule.steps.length > 0 && (
        <ol className="ml-5 list-decimal text-sm">
          {rule.steps.map((step, i) => (
            <li key={i}>{step}</li>
          ))}
        </ol>
      )}
      <CorrectionForm rule={rule} />
    </li>
  );
}
