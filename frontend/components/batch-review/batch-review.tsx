import type {
  BatchReview as BatchReviewValue,
  CatchAllProposal,
  ParentProposal,
} from "@/lib/api";
import { formatInstant } from "@/lib/format/dates";
import { AliasSection } from "./alias-section";
import { ChangesBanner, GoneSection } from "./changes";
import { ApproveBatchForm } from "./approve-batch-form";
import { RuleSections } from "./rule-sections";
import { Section, SourceLink } from "./section";

interface BatchReviewProps {
  batch: BatchReviewValue;
  showAll?: boolean;
}

/** Opens on what changed since the source's previous batch, if it has one. */
export function BatchReview({ batch, showAll = false }: BatchReviewProps) {
  const pending = batch.state === "pending";
  const approvalForm = `approve-batch-${batch.id}`;
  const changedOnly = batch.comparedWith !== null && !showAll;
  const rules = changedOnly
    ? batch.rules.filter((r) => r.change !== null)
    : batch.rules;
  const aliases = changedOnly
    ? batch.aliases.filter((a) => a.changed)
    : batch.aliases;
  return (
    <article>
      <h1 className="text-xl font-semibold">
        {batch.source ? batch.source.place : `${batch.origin} batch`}
      </h1>
      {batch.source && <SourceLink url={batch.source.url} />}
      <p className="mt-2 text-sm text-gray-700">
        Batch {batch.state}; run {batch.runState}. {batch.modelId},{" "}
        {batch.promptVersion}. Started {formatInstant(batch.startedAt)}
        {batch.finishedAt &&
          `, finished ${formatInstant(batch.finishedAt)}`}{" "}
        (Denver time).
      </p>
      {batch.replacedRuleIds.length > 0 && (
        <p className="text-sm text-amber-800">
          Approval replaces {batch.replacedRuleIds.length} current rule(s).
        </p>
      )}
      {batch.comparedWith && (
        <ChangesBanner
          batch={batch}
          comparedWith={batch.comparedWith}
          changedOnly={changedOnly}
        />
      )}
      {pending && (
        <div className="mt-3">
          <ApproveBatchForm id={approvalForm} batchId={batch.id} />
        </div>
      )}
      <RuleSections
        batchId={batch.id}
        batchPending={pending}
        changedOnly={changedOnly}
        rules={rules}
        dropped={batch.dropped}
      />
      <AliasSection
        batchId={batch.id}
        batchState={batch.state}
        approvalForm={approvalForm}
        changedOnly={changedOnly}
        aliases={aliases}
      />
      {batch.comparedWith && <GoneSection rules={batch.comparedWith.gone} />}
      <ParentSection parents={batch.parents} />
      <CatchAllSection catchAlls={batch.catchAlls} />
    </article>
  );
}

function ParentSection({ parents }: { parents: ParentProposal[] }) {
  return (
    <Section title="Parents" isEmpty={parents.length === 0}>
      <ul>
        {parents.map((parent) => (
          <li key={parent.id} className="py-2">
            <span className="font-medium">{parent.name}</span>{" "}
            <span className="text-sm text-gray-500">state: {parent.state}</span>
            <ul className="ml-5 list-disc text-sm">
              {parent.children.map((child) => (
                <li key={child}>{child}</li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </Section>
  );
}

function CatchAllSection({ catchAlls }: { catchAlls: CatchAllProposal[] }) {
  return (
    <Section title="Catch-all" isEmpty={catchAlls.length === 0}>
      <ul>
        {catchAlls.map((line) => (
          <li key={line.id} className="py-2">
            {line.quote ? (
              <blockquote className="border-l-2 border-gray-300 pl-2 text-sm">
                {line.quote}
              </blockquote>
            ) : (
              <p className="text-sm text-red-700">
                No passage of the source anchors this line; it will not be
                written.
              </p>
            )}
            <SourceLink url={line.sourceUrl} />{" "}
            <span className="text-sm text-gray-500">state: {line.state}</span>
          </li>
        ))}
      </ul>
    </Section>
  );
}
