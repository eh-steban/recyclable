import type {
  AliasProposal,
  BatchReview,
  BatchSummary,
  CatchAllProposal,
  ParentProposal,
  RuleProposal,
} from "@/lib/api/admin";
import type { components } from "@/lib/api/types";

type WireBatchSummary = components["schemas"]["BatchSummaryWire"];
type WireBatchDetail = components["schemas"]["BatchDetailWire"];
type WireRuleProposal = components["schemas"]["RuleProposalWire"];
type WireAliasProposal = components["schemas"]["AliasProposalWire"];

export const BATCH_ID = "00000000-0000-0000-0000-0000000000b1";
export const SOURCE_URL = "https://denvergov.org/recycling";

export function makeWireRuleProposal(
  overrides: Partial<WireRuleProposal> = {},
): WireRuleProposal {
  return {
    id: "00000000-0000-0000-0000-0000000000d1",
    material: "aluminum can",
    material_slug: "aluminum-cans",
    qualifier: null,
    source_wording: "Aluminum beverage cans",
    quote: "Aluminum beverage cans",
    source_url: SOURCE_URL,
    accepted_status: "accepted",
    disposition: "curbside_recycle",
    steps: [],
    effective_from: null,
    state: "pending",
    jev_read: null,
    jev_failures: 0,
    replaces_rule_id: null,
    change: null,
    ...overrides,
  };
}

export function makeWireAliasProposal(
  overrides: Partial<WireAliasProposal> = {},
): WireAliasProposal {
  return {
    id: "00000000-0000-0000-0000-0000000000a1",
    alias: "soda can",
    material: "aluminum can",
    reason: "people call it that",
    state: "pending",
    jev_read: null,
    changed: false,
    ...overrides,
  };
}

export function makeWireBatchDetail(
  overrides: Partial<WireBatchDetail> = {},
): WireBatchDetail {
  return {
    id: BATCH_ID,
    origin: "source",
    source: { url: SOURCE_URL, place: "City and County of Denver" },
    state: "pending",
    run_state: "finished",
    model_id: "claude-opus-5-5",
    prompt_version: "extract_rules_v2",
    started_at: "2026-12-13T09:00:00Z",
    finished_at: "2026-12-13T09:04:00Z",
    rules: [],
    dropped: [],
    aliases: [],
    parents: [],
    catch_alls: [],
    replaced_rule_ids: [],
    compared_with: null,
    ...overrides,
  };
}

export function makeWireBatchSummary(
  overrides: Partial<WireBatchSummary> = {},
): WireBatchSummary {
  return {
    id: BATCH_ID,
    origin: "source",
    source: { url: SOURCE_URL, place: "City and County of Denver" },
    state: "pending",
    run_state: "finished",
    model_id: "claude-opus-5-5",
    started_at: "2026-12-13T09:00:00Z",
    finished_at: "2026-12-13T09:04:00Z",
    counts: {
      rules: 0,
      failed: 0,
      dropped: 0,
      aliases: 0,
      parents: 0,
      catch_alls: 0,
    },
    proposed_name: null,
    ...overrides,
  };
}

export function makeRuleProposal(
  overrides: Partial<RuleProposal> = {},
): RuleProposal {
  return {
    id: "00000000-0000-0000-0000-0000000000d1",
    material: "aluminum can",
    materialSlug: "aluminum-cans",
    qualifier: null,
    sourceWording: "Aluminum beverage cans",
    quote: "Aluminum beverage cans",
    sourceUrl: SOURCE_URL,
    acceptedStatus: "accepted",
    disposition: "curbside_recycle",
    steps: [],
    effectiveFrom: null,
    state: "pending",
    jevRead: null,
    jevFailures: 0,
    replacesRuleId: null,
    change: null,
    ...overrides,
  };
}

export function makeAliasProposal(
  overrides: Partial<AliasProposal> = {},
): AliasProposal {
  return {
    id: "00000000-0000-0000-0000-0000000000a1",
    alias: "soda can",
    material: "aluminum can",
    reason: "people call it that",
    state: "pending",
    jevRead: null,
    changed: false,
    ...overrides,
  };
}

export function makeParentProposal(
  overrides: Partial<ParentProposal> = {},
): ParentProposal {
  return {
    id: "00000000-0000-0000-0000-0000000000f1",
    name: "metal can",
    children: ["aluminum can", "steel can"],
    state: "pending",
    ...overrides,
  };
}

export function makeCatchAllProposal(
  overrides: Partial<CatchAllProposal> = {},
): CatchAllProposal {
  return {
    id: "00000000-0000-0000-0000-0000000000c1",
    quote: "Everything else goes in the trash.",
    sourceUrl: SOURCE_URL,
    state: "pending",
    ...overrides,
  };
}

export function makeBatchReview(
  overrides: Partial<BatchReview> = {},
): BatchReview {
  return {
    id: BATCH_ID,
    origin: "source",
    source: { url: SOURCE_URL, place: "City and County of Denver" },
    state: "pending",
    runState: "finished",
    modelId: "claude-opus-5-5",
    promptVersion: "extract_rules_v2",
    startedAt: "2026-12-13T09:00:00Z",
    finishedAt: "2026-12-13T09:04:00Z",
    rules: [],
    dropped: [],
    aliases: [],
    parents: [],
    catchAlls: [],
    replacedRuleIds: [],
    comparedWith: null,
    ...overrides,
  };
}

export function makeBatchSummary(
  overrides: Partial<BatchSummary> = {},
): BatchSummary {
  return {
    id: BATCH_ID,
    origin: "source",
    source: { url: SOURCE_URL, place: "City and County of Denver" },
    state: "pending",
    runState: "finished",
    modelId: "claude-opus-5-5",
    startedAt: "2026-12-13T09:00:00Z",
    finishedAt: "2026-12-13T09:04:00Z",
    counts: {
      rules: 0,
      failed: 0,
      dropped: 0,
      aliases: 0,
      parents: 0,
      catchAlls: 0,
    },
    proposedName: null,
    ...overrides,
  };
}
