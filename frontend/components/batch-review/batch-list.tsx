import Link from "next/link";
import type { BatchSummary } from "@/lib/api";
import { formatInstant } from "@/lib/format/dates";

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
                {batch.source ? batch.source.place : `${batch.origin} batch`}
              </Link>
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
