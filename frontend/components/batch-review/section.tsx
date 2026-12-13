import { useId, type ReactNode } from "react";

interface SectionProps {
  title: string;
  isEmpty: boolean;
  children: ReactNode;
}

export function Section({ title, isEmpty, children }: SectionProps) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="mt-8">
      <h2 id={headingId} className="mb-2 text-lg font-semibold">
        {title}
      </h2>
      {isEmpty ? <p className="text-sm text-gray-500">None.</p> : children}
    </section>
  );
}

export function SourceLink({ url }: { url: string | null }) {
  if (!url) {
    return <span className="text-sm text-gray-500">no source</span>;
  }
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="text-sm break-all text-blue-700 hover:underline"
    >
      {url}
    </a>
  );
}
