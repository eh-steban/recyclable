import type { ReactNode } from "react";
import type { Action, ItemAnswer, LayerStatement } from "@/lib/api";

export const HEADING =
  "text-sm font-semibold uppercase tracking-wide text-gray-500";

type Status = ItemAnswer["status"] | "unknown";

const STATUS: Record<Status, [string, string]> = {
  accepted: ["Accepted", "bg-green-100 text-green-800"],
  rejected: ["Not accepted", "bg-red-100 text-red-800"],
  conditional: ["Conditional", "bg-yellow-100 text-yellow-800"],
  conflicted: ["Sources disagree", "bg-orange-100 text-orange-800"],
  not_confirmed: ["Not confirmed", "bg-gray-100 text-gray-700"],
  unknown: ["No single answer", "bg-gray-100 text-gray-700"],
};

export function StatusBadge({ status }: { status: Status }) {
  const [text, cls] = STATUS[status];
  return (
    <span className={`rounded-sm px-2 py-0.5 text-sm font-medium ${cls}`}>
      {text}
    </span>
  );
}

/** One layer's statement with its quote, source and dated label. */
export function LayerBlock({
  statement: s,
  children,
}: {
  statement: LayerStatement;
  children?: ReactNode;
}) {
  const label = s.dateLabel === "effective" ? "Effective" : "Verified on";
  return (
    <div className="border-t border-gray-200 pt-4">
      <h2 className={HEADING}>
        {s.layer === "state" ? "State" : "Local"}: {s.place.name}
      </h2>
      {children}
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

/** The action's steps; one from another page links to that page. */
export function StepList({ action }: { action: Action }) {
  return (
    <ul className="mt-2 list-disc space-y-1 pl-5 text-gray-700">
      {action.preparationSteps.map((step, i) => {
        const source = action.stepSources.find((s) => s.step === step)?.source;
        return (
          <li key={i}>
            {step}
            {source && (
              <>
                {" "}
                (
                <a
                  href={source.url}
                  className="text-blue-700 underline"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {source.title}
                </a>
                )
              </>
            )}
          </li>
        );
      })}
    </ul>
  );
}
