import Link from "next/link";
import type { MaterialSummary } from "@/lib/api";
import { StatusBadge } from "./layer-statement";

interface MaterialRowProps {
  material: MaterialSummary;
  href: string;
}

/**
 * One row in the jurisdiction landing page material list.
 */
export function MaterialRow({ material, href }: MaterialRowProps) {
  const { canonicalName, needsPreparation, citation, status, decidingLayer } =
    material;

  return (
    <li className="flex flex-col gap-1 border-b border-gray-100 py-4 last:border-0">
      <div className="flex items-center gap-3">
        <Link href={href} className="font-medium text-gray-900 hover:underline">
          {canonicalName}
        </Link>
        <StatusBadge status={status} />
        {decidingLayer && (
          <span className="text-xs text-gray-500">
            {decidingLayer === "state" ? "State" : "Local"} rule decides
          </span>
        )}
        {needsPreparation && decidingLayer === "local" && (
          <span className="rounded-sm bg-yellow-100 px-2 py-0.5 text-xs text-yellow-800">
            prep needed
          </span>
        )}
      </div>
      <p className="text-sm text-gray-500">
        Local rule source:{" "}
        <a
          href={citation.url}
          target="_blank"
          rel="noopener noreferrer"
          className="text-blue-600 hover:underline"
        >
          {citation.title}
        </a>
      </p>
    </li>
  );
}
