import type { MaterialPage } from "@/lib/api";
import { LayerBlock, StatusBadge } from "./layer-statement";

interface MaterialDetailProps {
  page: MaterialPage;
}

/**
 * Full material detail body -- renders all rule fields plus citations.
 */
export function MaterialDetail({ page }: MaterialDetailProps) {
  const { material, rule, citations, status, decidingLayer, layers } = page;
  // The headline gives the answer's status, as the row does; each layer's
  // block below carries its quote, source and dated label (INV-PROD-001).
  const deciding = layers.find((l) => l.layer === decidingLayer);
  const action = deciding?.action ?? null;
  // Exceptions and warnings belong to the local rule; showing them under a
  // state or split verdict would contradict the headline (AC-47).
  const localRule = decidingLayer === "local" ? rule : null;

  return (
    <article className="mx-auto max-w-2xl px-4 py-10">
      <h1 className="text-2xl font-bold text-gray-900">
        {material.canonicalName}
      </h1>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <span data-testid="headline-status" className="flex items-center gap-2">
          <StatusBadge status={status} />
          {deciding && (
            <span className="text-sm text-gray-500">
              {deciding.layer === "state" ? "State" : "Local"} rule decides
            </span>
          )}
        </span>
        {action && <DispositionBadge disposition={action.disposition} />}
      </div>

      {layers.length > 0 && (
        <section className="mt-6 space-y-4">
          {layers.map((l) => (
            <LayerBlock key={l.layer} statement={l}>
              <div className="mt-2 flex gap-2">
                {l.status && <StatusBadge status={l.status} />}
                {l.layer === decidingLayer && (
                  <span className="rounded-sm bg-blue-100 px-2 py-0.5 text-sm font-medium text-blue-800">
                    Decides
                  </span>
                )}
              </div>
            </LayerBlock>
          ))}
        </section>
      )}

      {action && action.preparationSteps.length > 0 && (
        <section className="mt-6">
          <h2 className="text-lg font-semibold text-gray-800">
            Preparation steps
          </h2>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-gray-700">
            {action.preparationSteps.map((step, i) => (
              <li key={i}>{step}</li>
            ))}
          </ul>
        </section>
      )}

      {localRule && localRule.exceptions.length > 0 && (
        <section className="mt-6">
          <h2 className="text-lg font-semibold text-gray-800">Exceptions</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-gray-700">
            {localRule.exceptions.map((exc, i) => (
              <li key={i}>{exc}</li>
            ))}
          </ul>
        </section>
      )}

      {localRule && localRule.warnings.length > 0 && (
        <section className="mt-6">
          <h2 className="text-lg font-semibold text-gray-800">Warnings</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-yellow-700">
            {localRule.warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </section>
      )}

      {citations.length > 0 && (
        <section className="mt-8 border-t border-gray-200 pt-6">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-500">
            Sources
          </h2>
          <ul className="mt-3 space-y-4">
            {citations.map((c, i) => (
              <li key={i}>
                <a
                  href={c.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-medium text-blue-600 hover:underline"
                >
                  {c.title}
                </a>
                {c.quote && (
                  <blockquote className="mt-1 border-l-2 border-gray-300 pl-3 text-sm italic text-gray-600">
                    {c.quote}
                  </blockquote>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}

function DispositionBadge({ disposition }: { disposition: string }) {
  return (
    <span
      data-testid="disposition"
      className="rounded-sm bg-blue-100 px-2 py-0.5 text-sm font-medium text-blue-800"
    >
      {disposition.replace(/_/g, " ")}
    </span>
  );
}
