import { describe, expect, it } from "vitest";
import { formatDay, formatInstant } from "@/lib/format/dates";

describe("formatInstant", () => {
  it("shows a UTC instant on Denver's date and clock", () => {
    expect(formatInstant("2026-12-22T01:02:44.640951Z")).toBe(
      "Dec 21, 2026, 6:02 PM",
    );
  });

  it("follows daylight saving time", () => {
    expect(formatInstant("2026-07-01T18:30:00Z")).toBe("Jul 1, 2026, 12:30 PM");
  });
});

describe("formatDay", () => {
  it("keeps the calendar date as written", () => {
    expect(formatDay("2027-01-01")).toBe("Jan 1, 2027");
  });
});
