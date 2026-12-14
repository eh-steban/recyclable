import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { fetchLiveRules } from "@/lib/api";
import { LiveRules } from "@/components/live-rules";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Live rules -- Recyclable admin",
  robots: { index: false, follow: false },
};

export default async function AdminLiveRulesPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  const live = await fetchLiveRules(slug);
  if (!live) {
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
      <LiveRules slug={slug} live={live} />
    </main>
  );
}
