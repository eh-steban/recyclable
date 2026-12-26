import type { LiveRule } from "@/lib/api/admin";
import type { components } from "@/lib/api/types";
import { SOURCE_URL } from "./batches";

type WireLiveRule = components["schemas"]["LiveRuleWire"];

export const LIVE_RULE_ID = "00000000-0000-0000-0000-0000000000e1";
export const PLACE_SLUG = "denver-co-us";

export function makeWireLiveRule(
  overrides: Partial<WireLiveRule> = {},
): WireLiveRule {
  return {
    id: LIVE_RULE_ID,
    material: "aluminum can",
    material_slug: "aluminum-cans",
    qualifier: null,
    accepted_status: "accepted",
    disposition: "curbside_recycle",
    quote: "Aluminum beverage cans",
    source_url: SOURCE_URL,
    steps: [],
    effective_from: null,
    confidence: "high",
    extraction_id: "00000000-0000-0000-0000-0000000000d1",
    ...overrides,
  };
}

export function makeLiveRule(overrides: Partial<LiveRule> = {}): LiveRule {
  return {
    id: LIVE_RULE_ID,
    material: "aluminum can",
    materialSlug: "aluminum-cans",
    qualifier: null,
    acceptedStatus: "accepted",
    disposition: "curbside_recycle",
    quote: "Aluminum beverage cans",
    sourceUrl: SOURCE_URL,
    steps: [],
    effectiveFrom: null,
    confidence: "high",
    extractionId: "00000000-0000-0000-0000-0000000000d1",
    ...overrides,
  };
}
