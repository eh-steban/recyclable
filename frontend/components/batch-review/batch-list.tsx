import Link from "next/link";
import type { BatchSummary } from "@/lib/api";
import { formatInstant } from "@/lib/format/dates";
import { ApproveBatchForm } from "./approve-batch-form";

export function BatchList({ batches }: { batches: BatchSummary[] }) {
  if (batches.length === 0) {
    return <p className="text-sm text-gray-600">No batches yet.</p>;
  }
  return (
    <table className="w-full text-left text-sm">
      <thead>
        <tr className="border-b border-gray-300">
          <th className="py-1 pr-3">Batch</th>
          <th className="pr-3">State</th>
          <th className="pr-3">Run</th>
          <th className="pr-3">Started (Denver time)</th>
          <th className="pr-3">Rules</th>
          <th className="pr-3">Failed</th>
          <th className="pr-3">Dropped</th>
          <th className="pr-3">Aliases</th>
          <th className="pr-3">Parents</th>
          <th>Catch-all</th>
        </tr>
      </thead>
      <tbody>
        {batches.map((batch) => (
          <tr key={batch.id} className="border-b border-gray-200">
            <td className="py-1 pr-3">
              <Link
                href={`/admin/ingestion/${batch.id}`}
                className="text-blue-700 hover:underline"
              >
                {batchName(batch)}
              </Link>
              <NameApproval batch={batch} />
            </td>
            <td className="pr-3">{batch.state}</td>
            <td className="pr-3">{batch.runState}</td>
            <td className="pr-3">{formatInstant(batch.startedAt)}</td>
            <td className="pr-3">{batch.counts.rules}</td>
            <td className="pr-3">{batch.counts.failed}</td>
            <td className="pr-3">{batch.counts.dropped}</td>
            <td className="pr-3">{batch.counts.aliases}</td>
            <td className="pr-3">{batch.counts.parents}</td>
            <td>{batch.counts.catchAlls}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function batchName({ source, proposedName, origin }: BatchSummary): string {
  if (source) return source.place;
  return proposedName ? `Name: ${proposedName.alias}` : `${origin} batch`;
}

/** A batch of one name is small enough to read and approve in its row. */
function NameApproval({ batch }: { batch: BatchSummary }) {
  const name = batch.proposedName;
  if (!name) return null;
  const form = `approve-batch-${batch.id}`;
  return (
    <div className="mt-1 text-gray-700">
      <p>for {name.material}</p>
      <p className="text-gray-500">{name.reason}</p>
      {batch.state === "pending" && name.state === "pending" && (
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <label className="inline-flex items-center gap-1">
            <input
              type="checkbox"
              form={form}
              name="analogies"
              value={name.id}
              aria-label={`${name.alias} is an analogy`}
            />
            analogy
          </label>
          <ApproveBatchForm id={form} batchId={batch.id} />
        </div>
      )}
    </div>
  );
}
