import type { Metadata } from "next";
import Link from "next/link";
import { PlaceList } from "@/components/drop-off-places";
import { fetchDropOffPlaces } from "@/lib/api";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Drop-off places -- Recyclable admin",
  robots: { index: false, follow: false },
};

export default async function AdminDropOffPage() {
  const places = await fetchDropOffPlaces();
  return (
    <main className="mx-auto max-w-5xl px-4 py-8">
      <Link
        href="/admin/ingestion"
        className="text-sm text-blue-700 hover:underline"
      >
        All batches
      </Link>
      <PlaceList places={places} />
    </main>
  );
}
