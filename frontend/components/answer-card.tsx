import type {
  Action,
  Candidate,
  ItemAnswer,
  LayerStatement,
  Lookup,
  Note,
  Refusal,
} from "@/lib/api";

interface AnswerCardProps {
  lookup: Lookup;
}

const HEADING = "text-sm font-semibold uppercase tracking-wide text-gray-500";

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

function LayerBlock({ statement: s }: { statement: LayerStatement }) {
  const label = s.dateLabel === "effective" ? "Effective" : "Verified on";
  return (
    <div className="border-t border-gray-200 pt-4">
      <h2 className={HEADING}>
        {s.layer === "state" ? "State" : "Local"}: {s.place.name}
      </h2>
      <blockquote
        className={[
          "mt-2 border-l-2 border-gray-300 pl-3",
          "text-sm italic text-gray-600",
        ].join(" ")}
      >
        {s.quote}
      </blockquote>
      <p className="mt-1 text-sm">
        <a
          href={s.source.url}
          target="_blank"
          rel="noopener noreferrer"
          className="font-medium text-blue-600 hover:underline"
        >
          {s.source.title}
        </a>
      </p>
      <p className="text-xs text-gray-500">{`${label} ${s.date}`}</p>
    </div>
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

const STATUS: Record<ItemAnswer["status"], [string, string]> = {
  accepted: ["Accepted", "bg-green-100 text-green-800"],
  rejected: ["Not accepted", "bg-red-100 text-red-800"],
  conditional: ["Conditional", "bg-yellow-100 text-yellow-800"],
  conflicted: ["Sources disagree", "bg-orange-100 text-orange-800"],
  not_confirmed: ["Not confirmed", "bg-gray-100 text-gray-700"],
};

function StatusBadge({ status }: { status: ItemAnswer["status"] }) {
  const [text, cls] = STATUS[status];
  return (
    <span className={`rounded-sm px-2 py-0.5 text-sm font-medium ${cls}`}>
      {text}
    </span>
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
