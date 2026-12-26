import type { AliasProposal } from "@/lib/api";
import { approveAlias, rejectAlias } from "@/app/admin/ingestion/actions";
import { JevRead } from "./jev-read";
import { ReviewButton } from "./review-button";
import { Section } from "./section";

const REJECTABLE = new Set(["pending", "jev_rejected"]);

/** A longer list of other aliases starts folded, so the doubtful ones stand out. */
const FOLD_ABOVE = 10;

interface AliasSectionProps {
  batchId: string;
  batchState: string;
  /** The batch's approval form, which the analogy checkboxes belong to. */
  approvalForm: string;
  /** The unchanged aliases are left out, so an empty list says so. */
  changedOnly: boolean;
  aliases: AliasProposal[];
}

/**
 * A Jev-rejected alias is marked; once the batch is approved it can be approved
 * alone (AC-72, AC-77, D33). Either approval can mark the alias an analogy (D72).
 */
export function AliasSection({
  batchId,
  batchState,
  approvalForm,
  changedOnly,
  aliases,
}: AliasSectionProps) {
  const canApproveAlone = batchState === "approved";
  const doubtful = aliases.filter((a) => a.state === "jev_rejected");
  const others = aliases.filter((a) => a.state !== "jev_rejected");
  const row = (alias: AliasProposal) => (
    <li key={alias.id} className="border-b border-gray-200 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{alias.alias}</span>
        <span className="text-sm">for {alias.material}</span>
        {alias.changed && (
          <span className="text-sm text-amber-800">new or changed</span>
        )}
        {alias.state === "jev_rejected" ? (
          <span className="rounded-sm bg-red-100 px-1 text-sm text-red-800">
            rejected by Jev
          </span>
        ) : (
          <span className="text-sm text-gray-500">state: {alias.state}</span>
        )}
        {batchState === "pending" && alias.state === "pending" && (
          <label className="inline-flex items-center gap-1 text-sm">
            <input
              type="checkbox"
              form={approvalForm}
              name="analogies"
              value={alias.id}
            />
            analogy
          </label>
        )}
        {batchState === "pending" && REJECTABLE.has(alias.state) && (
          <ReviewButton
            label="Reject alias"
            step={rejectAlias.bind(null, batchId, alias.id)}
          />
        )}
        {canApproveAlone && alias.state === "jev_rejected" && (
          <ReviewButton
            label="Approve alias alone"
            step={approveAlias.bind(null, batchId, alias.id, false)}
          />
        )}
        {canApproveAlone && alias.state === "jev_rejected" && (
          <ReviewButton
            label="Approve as analogy"
            step={approveAlias.bind(null, batchId, alias.id, true)}
          />
        )}
      </div>
      <p className="text-sm text-gray-600">Reason: {alias.reason}</p>
      <JevRead read={alias.jevRead} />
    </li>
  );
  return (
    <Section
      title={changedOnly ? "Aliases, changed only" : "Aliases"}
      isEmpty={aliases.length === 0}
    >
      <ul>{doubtful.map(row)}</ul>
      {others.length > 0 && (
        <details className="mt-3" open={others.length <= FOLD_ABOVE}>
          <summary className="cursor-pointer text-sm font-medium">
            {others.length} other {others.length === 1 ? "name" : "names"}
          </summary>
          <ul>{others.map(row)}</ul>
        </details>
      )}
    </Section>
  );
}
