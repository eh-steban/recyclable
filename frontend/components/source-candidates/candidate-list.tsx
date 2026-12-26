import { useId } from "react";
import type { SourceCandidate } from "@/lib/api";
import { ApproveCandidateForm } from "./approve-candidate-form";

interface CandidateListProps {
  place: string;
  /** Already ranked by the backend. */
  candidates: SourceCandidate[];
}

export function CandidateList({ place, candidates }: CandidateListProps) {
  return (
    <article>
      <h1 className="text-xl font-semibold">Source candidates: {place}</h1>
      {candidates.length === 0 ? (
        <p className="mt-4 text-sm text-gray-500">No candidates.</p>
      ) : (
        <ol className="mt-4">
          {candidates.map((candidate, i) => (
            <CandidateItem
              key={candidate.id}
              rank={i + 1}
              candidate={candidate}
            />
          ))}
        </ol>
      )}
    </article>
  );
}

function CandidateItem({
  rank,
  candidate,
}: {
  rank: number;
  candidate: SourceCandidate;
}) {
  const titleId = useId();
  return (
    <li aria-labelledby={titleId} className="border-b border-gray-200 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm text-gray-500">{rank}.</span>
        <a
          id={titleId}
          href={candidate.url}
          target="_blank"
          rel="noopener noreferrer"
          className="font-medium break-all text-blue-700 hover:underline"
        >
          {candidate.title ?? candidate.url}
        </a>
        <span className="rounded-sm bg-gray-100 px-1 text-sm">
          {candidate.state}
        </span>
      </div>
      {candidate.title && (
        <p className="text-sm break-all text-gray-600">{candidate.url}</p>
      )}
      {candidate.state === "refused" ? (
        <p className="text-sm text-red-700">{candidate.refusal}</p>
      ) : (
        <p className="text-sm">
          {candidate.official ? "official" : "not official"}, layer:{" "}
          {candidate.layer}, {candidate.domainClass}, trust weight:{" "}
          {candidate.trustWeight}
        </p>
      )}
      {candidate.state === "listed" && (
        <ApproveCandidateForm candidateId={candidate.id} />
      )}
    </li>
  );
}
