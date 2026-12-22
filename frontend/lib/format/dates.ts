import { TZDate } from "@date-fns/tz";
import { format, parseISO } from "date-fns";

// The page renders on the server, whose clock is UTC, so the zone is named.
const ZONE = "America/Denver";

/** An instant in Denver time: "Dec 21, 2026, 6:02 PM". */
export function formatInstant(iso: string): string {
  return format(new TZDate(iso, ZONE), "MMM d, yyyy, h:mm a");
}

/** A calendar date, which has no time zone: "Jan 1, 2027". */
export function formatDay(isoDate: string): string {
  return format(parseISO(isoDate), "MMM d, yyyy");
}
