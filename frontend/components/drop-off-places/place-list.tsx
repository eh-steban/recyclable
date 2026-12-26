import { useId } from "react";
import type { DropOffPlace, PlaceTakes } from "@/lib/api";
import { quoteLink } from "./quote-link";
import { ReviewForm } from "./review-form";

/** Places waiting for a review come first; reviewed ones are folded away. */
export function PlaceList({ places }: { places: DropOffPlace[] }) {
  const waiting = places.filter((place) => !place.review || place.changed);
  const reviewed = places.filter((place) => place.review && !place.changed);
  return (
    <article>
      <h1 className="text-xl font-semibold">Drop-off places</h1>
      <p className="mt-2 text-sm text-gray-700">
        {reviewed.length} of {places.length} reviewed. Check that each quote
        says the place takes the item. Links open in a new tab, at the quote
        where the page allows it. In a PDF, or behind a picture you have to
        click, look for the words yourself.
      </p>
      <ol className="mt-4 space-y-4">
        {waiting.map((place) => (
          <li
            key={place.name}
            className="rounded-sm border border-gray-300 p-4"
          >
            <Place place={place} />
          </li>
        ))}
      </ol>
      {reviewed.length > 0 && (
        <>
          <h2 className="mt-8 text-lg font-semibold">Reviewed</h2>
          <ul className="mt-2 space-y-2">
            {reviewed.map((place) => (
              <li key={place.name}>
                <details className="rounded-sm border border-gray-300 p-3">
                  <summary className="cursor-pointer text-sm">
                    {place.name}: {lastReview(place)}
                  </summary>
                  <Place place={place} />
                </details>
              </li>
            ))}
          </ul>
        </>
      )}
    </article>
  );
}

function Place({ place }: { place: DropOffPlace }) {
  const headingId = useId();
  const facts = [
    ["Address", place.address],
    ["Serves", place.place],
    ["Phone", place.phone],
    ["Hours", place.hours],
    ["Fee", place.fee],
    ["Who", place.who],
  ].filter(([, value]) => value);
  return (
    <section aria-labelledby={headingId}>
      <h3 id={headingId} className="font-semibold">
        {place.name}
        {!place.address && (
          <span className="font-normal text-gray-600"> (home pickup)</span>
        )}
      </h3>
      {place.changed && (
        <p className="text-sm text-amber-800">
          Changed since you marked it {lastReview(place)}.
        </p>
      )}
      <dl className="mt-1 text-sm">
        {facts.map(([label, value]) => (
          <div key={label} className="flex gap-2">
            <dt className="w-16 shrink-0 text-gray-600">{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <ul className="mt-3 space-y-3">
        {byQuote(place.takes).map(({ takes, kinds }) => (
          <li key={`${takes.sourceUrl} ${takes.quote} ${takes.limit}`}>
            <span className="text-sm font-medium">{kinds.join(", ")}</span>
            <blockquote className="border-l-2 border-gray-300 pl-2 text-sm">
              {takes.quote}
            </blockquote>
            {takes.limit && (
              <p className="text-sm text-gray-600">Limit: {takes.limit}</p>
            )}
            <a
              href={quoteLink(takes.sourceUrl, takes.quote)}
              target="_blank"
              rel="noopener noreferrer"
              className="text-sm break-all text-blue-700 hover:underline"
            >
              {takes.sourceUrl}
            </a>
          </li>
        ))}
      </ul>
      <ReviewForm place={place} />
    </section>
  );
}

function lastReview({ review }: DropOffPlace) {
  return review?.note ? `${review.verdict} (${review.note})` : review?.verdict;
}

/** One quote often covers several items; it is read once. */
function byQuote(takes: PlaceTakes[]) {
  const groups = new Map<string, { takes: PlaceTakes; kinds: string[] }>();
  for (const one of takes) {
    const key = JSON.stringify([one.sourceUrl, one.quote, one.limit]);
    const group = groups.get(key) ?? { takes: one, kinds: [] };
    group.kinds.push(
      one.only.length ? `${one.kind}: ${one.only.join(", ")}` : one.kind,
    );
    groups.set(key, group);
  }
  return [...groups.values()];
}
