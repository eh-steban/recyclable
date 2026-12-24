import type { Metadata } from "next";
import Link from "next/link";
import { DENVER_SLUG, fetchBatches } from "@/lib/api";
import { BatchList } from "@/components/batch-review";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Ingestion batches -- Recyclable admin",
  robots: { index: false, follow: false },
};

export default async function AdminIngestionPage() {
  const batches = await fetchBatches();
  return (
    <main className="mx-auto max-w-5xl px-4 py-8">
      <h1 className="mb-4 text-xl font-semibold">Ingestion batches</h1>
      <Link
        href={`/admin/ingestion/rules/${DENVER_SLUG}`}
        className="mb-4 inline-block text-sm text-blue-700 hover:underline"
      >
        Live rules for Denver
      </Link>
      <Link
        href={`/admin/ingestion/candidates?place=${DENVER_SLUG}`}
        className="mb-4 ml-4 inline-block text-sm text-blue-700 hover:underline"
      >
        Source candidates for Denver
      </Link>
      <Link
        href="/admin/drop-off"
        className="mb-4 ml-4 inline-block text-sm text-blue-700 hover:underline"
      >
        Drop-off places
      </Link>
      <BatchList batches={batches} />
    </main>
  );
}
