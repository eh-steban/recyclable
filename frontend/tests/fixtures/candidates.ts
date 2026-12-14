import type { SourceCandidate } from "@/lib/api/admin";
import type { components } from "@/lib/api/types";

type WireCandidate = components["schemas"]["CandidateWire"];

export const CANDIDATE_ID = "00000000-0000-0000-0000-0000000000c1";
export const CANDIDATE_URL = "https://www.denvergov.org/accepted-for-recycling";
export const PLACE_NAME = "City and County of Denver";

export function makeWireCandidate(
  overrides: Partial<WireCandidate> = {},
): WireCandidate {
  return {
    id: CANDIDATE_ID,
    url: CANDIDATE_URL,
    title: "Accepted for Recycling",
    state: "listed",
    official: true,
    layer: "local",
    domain_class: "gov",
    trust_weight: 3,
    refusal: null,
    found_at: "2026-12-13T09:00:00Z",
    ...overrides,
  };
}

export function makeSourceCandidate(
  overrides: Partial<SourceCandidate> = {},
): SourceCandidate {
  return {
    id: CANDIDATE_ID,
    url: CANDIDATE_URL,
    title: "Accepted for Recycling",
    state: "listed",
    official: true,
    layer: "local",
    domainClass: "gov",
    trustWeight: 3,
    refusal: null,
    foundAt: "2026-12-13T09:00:00Z",
    ...overrides,
  };
}
