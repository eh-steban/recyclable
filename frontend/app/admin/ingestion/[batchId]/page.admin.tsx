import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { fetchBatch } from "@/lib/api";
import { BatchReview } from "@/components/batch-review";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Batch review -- Recyclable admin",
  robots: { index: false, follow: false },
};

export default async function AdminBatchPage({
  params,
  searchParams,
}: {
  params: Promise<{ batchId: string }>;
  searchParams: Promise<{ show?: string | string[] }>;
}) {
  const { batchId } = await params;
  const { show } = await searchParams;
  const batch = await fetchBatch(batchId);
  if (!batch) {
    notFound();
  }
  return (
    <main className="mx-auto max-w-5xl px-4 py-8">
      <Link
        href="/admin/ingestion"
        className="text-sm text-blue-700 hover:underline"
      >
        All batches
      </Link>
      <BatchReview batch={batch} showAll={show === "all"} />
    </main>
  );
}
