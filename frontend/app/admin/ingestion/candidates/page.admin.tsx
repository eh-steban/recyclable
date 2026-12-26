import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { DENVER_SLUG, fetchCandidates } from "@/lib/api";
import { CandidateList } from "@/components/source-candidates";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Source candidates -- Recyclable admin",
  robots: { index: false, follow: false },
};

export default async function AdminCandidatesPage({
  searchParams,
}: {
  searchParams: Promise<{ place?: string | string[] }>;
}) {
  const { place } = await searchParams;
  const slug = typeof place === "string" && place ? place : DENVER_SLUG;
  const found = await fetchCandidates(slug);
  if (!found) {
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
      <CandidateList place={found.place} candidates={found.candidates} />
    </main>
  );
}
