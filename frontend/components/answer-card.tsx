import type {
  Action,
  Candidate,
  ItemAnswer,
  Lookup,
  Note,
  Refusal,
} from "@/lib/api";
import { HEADING, LayerBlock, StatusBadge } from "./layer-statement";

interface AnswerCardProps {
  lookup: Lookup;
}

export function AnswerCard({ lookup }: AnswerCardProps) {
  return (
    <article className="rounded-lg border border-gray-200 bg-white p-6 shadow-xs">
      <LookupBody lookup={lookup} />
    </article>
  );
}

function LookupBody({ lookup }: { lookup: Lookup }) {
  switch (lookup.kind) {
    case "answer":
      return <AnswerBody answer={lookup} />;
    case "refusal":
      return <p className="text-gray-600">{refusalText(lookup)}</p>;
    case "not_found":
      return <Suggestions closest={lookup.closest} />;
    case "candidates":
      return <CandidateList candidates={lookup.candidates} />;
    case "place_candidates":
      return (
        <>
          <p className="text-gray-700">
            That ZIP code spans more than one place. Which place do you mean?
          </p>
          <ul className="mt-2 list-disc pl-5 text-gray-700">
            {lookup.places.map((p) => (
              <li key={p.slug}>{p.name}</li>
            ))}
          </ul>
        </>
      );
  }
}

function AnswerBody({ answer }: { answer: ItemAnswer }) {
  return (
    <>
      <StatusBadge status={answer.status} />
      {answer.action && <ActionBlock action={answer.action} />}
      <section className="mt-6 space-y-4">
        {answer.layers.map((l, i) => (
          <LayerBlock key={i} statement={l} />
        ))}
      </section>
      {answer.notes.length > 0 && (
        <section className="mt-6">
          <h2 className={HEADING}>Notes</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-gray-700">
            {answer.notes.map((n, i) => (
              <li key={i}>
                <NoteText note={n} />
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

function ActionBlock({ action }: { action: Action }) {
  return (
    <section className="mt-4">
      <p className="text-gray-800">What to do: {action.disposition}</p>
      {action.preparationSteps.length > 0 && (
        <ul className="mt-2 list-disc space-y-1 pl-5 text-gray-700">
          {action.preparationSteps.map((step, i) => (
            <li key={i}>{step}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

function CandidateList({ candidates }: { candidates: Candidate[] }) {
  return (
    <>
      <p className="text-gray-700">This could be one of several items:</p>
      <ul className="mt-4 space-y-6">
        {candidates.map((c, i) => (
          <li key={i}>
            <h3 className="mb-2 font-medium text-gray-800">
              {c.qualifier
                ? `${c.material.name} (${c.qualifier})`
                : c.material.name}
            </h3>
            {c.answer.kind === "answer" ? (
              <AnswerBody answer={c.answer} />
            ) : (
              <span className="text-sm text-gray-500">No verified answer</span>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

function Suggestions({ closest }: { closest: string[] }) {
  return (
    <>
      <p className="text-gray-700">No known item matched.</p>
      {closest.length > 0 && (
        <>
          <p className="mt-2 text-gray-700">Did you mean:</p>
          <ul className="mt-1 list-disc pl-5 text-gray-700">
            {closest.map((name) => (
              <li key={name}>{name}</li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

function refusalText({ reason }: Refusal): string {
  switch (reason) {
    case "out_of_jurisdiction":
      return "We only cover places in Colorado.";
    case "no_evidence":
      return "No current rule covers this item.";
    default:
      return "We cannot verify an answer for this item.";
  }
}

function NoteText({ note }: { note: Note }) {
  switch (note.code) {
    case "not_confirmed":
      return "Your city has not confirmed whether it takes this item.";
    case "state_requires_collection":
      return `Colorado requires this item's collection by ${note.by}.`;
    case "city_help":
      return (
        <a
          href={note.url}
          target="_blank"
          rel="noopener noreferrer"
          className="text-blue-600 hover:underline"
        >
          Ask your city
        </a>
      );
    case "program_may_differ":
      return "We have no local rules here; your city's program may differ.";
    case "left_to_city":
      return "The state leaves this item to each city.";
    case "hauler_may_differ":
      return "A private hauler's rules may differ.";
    case "tiebreak_followed":
      return `The ${note.layer} rules disagree; the safer step is shown.`;
    case "options":
      return `The ${note.layer} rules give more than one option.`;
    case "unverified_word":
      return `We did not verify whether "${note.word}" changes this answer.`;
    case "basis":
      return `Answered from the rule for ${note.material.name}.`;
  }
}
