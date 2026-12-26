import type { JevRead as JevReadValue } from "@/lib/api";

export function JevRead({ read }: { read: JevReadValue | null }) {
  if (!read) {
    return <p className="text-sm text-gray-500">Jev has not read this.</p>;
  }
  return (
    <ul className="text-sm text-gray-600">
      {read.answers.map((answer) => (
        <li key={answer.question}>
          {read.model} {answer.question}: {answer.choice} (
          {answer.probability.toFixed(2)})
        </li>
      ))}
    </ul>
  );
}
