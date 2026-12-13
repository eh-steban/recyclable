import type { Metadata } from "next";
import { fetchBatches } from "@/lib/api";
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
      <BatchList batches={batches} />
    </main>
  );
}
