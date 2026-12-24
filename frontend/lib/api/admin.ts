/**
 * Admin batch-review ACL -- types, translators and request helpers for
 * the local-only admin page (private/specs/contracts/ingestion-report.md).
 */

import "server-only";
import type { components } from "./types";
import { apiClient } from "./client";

type WireBatchSummary = components["schemas"]["BatchSummaryWire"];
type WireBatchDetail = components["schemas"]["BatchDetailWire"];
type WireBatchSource = components["schemas"]["BatchSourceWire"];
type WireRuleProposal = components["schemas"]["RuleProposalWire"];
type WirePreviousRule = components["schemas"]["PreviousRuleWire"];
type WireRuleChange = components["schemas"]["RuleChangeWire"];
type WireAliasProposal = components["schemas"]["AliasProposalWire"];
type WireParentProposal = components["schemas"]["ParentProposalWire"];
type WireCatchAllProposal = components["schemas"]["CatchAllProposalWire"];
type WireJevRead = components["schemas"]["JevReadWire"];
type WireAdminError = components["schemas"]["AdminErrorWire"];
type WireLiveRule = components["schemas"]["LiveRuleWire"];
type WireLiveRules = components["schemas"]["LiveRulesWire"];
type WireRuleCorrection = components["schemas"]["RuleCorrectionWire"];
type WireCandidate = components["schemas"]["CandidateWire"];
type WireCandidates = components["schemas"]["CandidatesWire"];
type WirePlace = components["schemas"]["ListedPlaceWire"];
type WirePlaceReview = components["schemas"]["PlaceReviewRequestWire"];
type WireCandidateApproval = components["schemas"]["CandidateApprovalWire"];

// -- Presentation-context types -----------------------------------------------

interface BatchSource {
  url: string;
  place: string;
}

interface BatchCounts {
  rules: number;
  failed: number;
  dropped: number;
  aliases: number;
  parents: number;
  catchAlls: number;
}

export interface BatchSummary {
  id: string;
  /** 'source' | 'demand'; a demand batch has no source. */
  origin: string;
  source: BatchSource | null;
  /** 'pending' | 'approved' | 'retired' */
  state: string;
  /** 'running' | 'waiting' | 'finished' | 'failed' */
  runState: string;
  modelId: string;
  startedAt: string;
  finishedAt: string | null;
  counts: BatchCounts;
  /** Set only on a demand batch that proposes one alias and nothing else. */
  proposedName: ProposedName | null;
}

interface ProposedName {
  id: string;
  alias: string;
  material: string;
  reason: string;
  state: string;
}

interface JevAnswer {
  question: string;
  choice: string;
  probability: number;
}

export interface JevRead {
  model: string;
  answers: JevAnswer[];
}

interface RuleStep {
  statedSupport: string;
  quote: string | null;
  /** Set when quoted from another page than the rule's own. */
  sourceUrl: string | null;
}

/** The rule as the source's previous batch proposed it. */
export interface PreviousRule {
  material: string;
  qualifier: string | null;
  quote: string | null;
  acceptedStatus: string;
  disposition: string;
  steps: RuleStep[];
  effectiveFrom: string | null;
}

export interface RuleChange {
  /** Null for a rule the previous batch did not have. */
  previous: PreviousRule | null;
  /**
   * 'name' | 'answer' | 'effective_from' | 'steps' | 'quote' | 'flagged' |
   * 'link' | 'replaces' | 'rejected_before' | 'approved_before'
   */
  differences: string[];
}

export interface RuleProposal {
  id: string;
  material: string;
  /** The stored material the rule is linked to, or null for a new one. */
  materialSlug: string | null;
  qualifier: string | null;
  sourceWording: string;
  /** Null only on a dropped rule. */
  quote: string | null;
  sourceUrl: string | null;
  acceptedStatus: string;
  disposition: string;
  steps: RuleStep[];
  effectiveFrom: string | null;
  /** 'pending' | 'failed' | 'dropped' | 'rejected' | 'approved' */
  state: string;
  jevRead: JevRead | null;
  jevFailures: number;
  replacesRuleId: string | null;
  /** Null when unchanged, or when the batch has no `comparedWith`. */
  change: RuleChange | null;
}

export interface AliasProposal {
  id: string;
  alias: string;
  material: string;
  reason: string;
  /** 'pending' | 'jev_rejected' | 'rejected' | 'approved' */
  state: string;
  jevRead: JevRead | null;
  changed: boolean;
}

export interface ParentProposal {
  id: string;
  name: string;
  children: string[];
  state: string;
}

export interface CatchAllProposal {
  id: string;
  /** Null when no passage of the source anchors it; never written. */
  quote: string | null;
  sourceUrl: string | null;
  state: string;
}

/** The source's previous batch, which the changes are measured from. */
export interface ComparedWith {
  startedAt: string;
  /** 'pending' | 'approved' | 'retired' */
  state: string;
  /** Its unapproved rules this batch has no counterpart for. */
  gone: PreviousRule[];
}

export interface BatchReview {
  id: string;
  origin: string;
  source: BatchSource | null;
  state: string;
  runState: string;
  modelId: string;
  promptVersion: string;
  startedAt: string;
  finishedAt: string | null;
  rules: RuleProposal[];
  dropped: RuleProposal[];
  aliases: AliasProposal[];
  parents: ParentProposal[];
  catchAlls: CatchAllProposal[];
  replacedRuleIds: string[];
  /** Null when there is no earlier run to compare with. */
  comparedWith: ComparedWith | null;
}

export interface LiveRule {
  id: string;
  material: string;
  materialSlug: string;
  qualifier: string | null;
  acceptedStatus: string;
  disposition: string;
  quote: string;
  sourceUrl: string;
  steps: string[];
  effectiveFrom: string | null;
  /** 'low' on a rule approved while flagged failed. */
  confidence: string;
  /** Null only on a hand-seeded rule. */
  extractionId: string | null;
}

export interface LiveRules {
  place: string;
  rules: LiveRule[];
}

/** The owner's corrected version of a live rule. */
export interface RuleCorrection {
  acceptedStatus: WireRuleCorrection["accepted_status"];
  disposition: WireRuleCorrection["disposition"];
  qualifier: string | null;
  effectiveFrom: string | null;
  steps: string[];
  statedSupport: string;
}

/** A page discovery found for a place; only approval registers it. */
export interface SourceCandidate {
  id: string;
  url: string;
  title: string | null;
  state: WireCandidate["state"];
  /** Null, like the rest of the sort, on a refused candidate. */
  official: boolean | null;
  layer: WireCandidate["layer"];
  domainClass: WireCandidate["domain_class"];
  trustWeight: number | null;
  refusal: string | null;
  foundAt: string;
}

/** Highest trust weight first, refused candidates last, as the backend sends. */
export interface SourceCandidates {
  place: string;
  candidates: SourceCandidate[];
}

export interface CandidateApproval {
  region: string;
  /** A page or a range like `102-106`; a PDF only. */
  pages: string | null;
  /** A site people take their recycling to, not curbside pickup. */
  dropOff: boolean;
  /** A PDF whose lists stand side by side; not one with an unruled table. */
  inColumns: boolean;
}

/** `invalid_input` is a body the backend's own validation refused. */
type ReviewError =
  | WireAdminError["error"]
  | "invalid_input"
  | "network_error"
  | "internal_error";

type Refusal = { ok: false; error: ReviewError; detail: string | null };

/** Outcome of one review step; the page re-reads the batch on success. */
export type ReviewResult = { ok: true } | Refusal;

/** A stored correction comes back as its batch, to review before approval. */
export type CorrectionResult = { ok: true; batch: BatchReview } | Refusal;

// -- Translation functions ----------------------------------------------------

function translateSource(w: WireBatchSource | null): BatchSource | null {
  return w ? { url: w.url, place: w.place } : null;
}

function translateJevRead(w: WireJevRead | null): JevRead | null {
  if (!w) return null;
  return {
    model: w.model,
    answers: w.answers.map((a) => ({
      question: a.question,
      choice: a.choice,
      probability: a.probability,
    })),
  };
}

function translateStep(w: components["schemas"]["StepWire"]): RuleStep {
  return {
    statedSupport: w.stated_support,
    quote: w.quote,
    sourceUrl: w.source_url,
  };
}

function translateBatchSummary(w: WireBatchSummary): BatchSummary {
  return {
    id: w.id,
    origin: w.origin,
    source: translateSource(w.source),
    state: w.state,
    runState: w.run_state,
    modelId: w.model_id,
    startedAt: w.started_at,
    finishedAt: w.finished_at,
    counts: {
      rules: w.counts.rules,
      failed: w.counts.failed,
      dropped: w.counts.dropped,
      aliases: w.counts.aliases,
      parents: w.counts.parents,
      catchAlls: w.counts.catch_alls,
    },
    proposedName: w.proposed_name,
  };
}

function translatePreviousRule(w: WirePreviousRule): PreviousRule {
  return {
    material: w.material,
    qualifier: w.qualifier,
    quote: w.quote,
    acceptedStatus: w.accepted_status,
    disposition: w.disposition,
    steps: w.steps.map(translateStep),
    effectiveFrom: w.effective_from,
  };
}

function translateRuleChange(w: WireRuleChange | null): RuleChange | null {
  if (!w) return null;
  return {
    previous: w.previous ? translatePreviousRule(w.previous) : null,
    differences: [...w.differences],
  };
}

function translateRuleProposal(w: WireRuleProposal): RuleProposal {
  return {
    id: w.id,
    material: w.material,
    materialSlug: w.material_slug,
    qualifier: w.qualifier,
    sourceWording: w.source_wording,
    quote: w.quote,
    sourceUrl: w.source_url,
    acceptedStatus: w.accepted_status,
    disposition: w.disposition,
    steps: w.steps.map(translateStep),
    effectiveFrom: w.effective_from,
    state: w.state,
    jevRead: translateJevRead(w.jev_read),
    jevFailures: w.jev_failures,
    replacesRuleId: w.replaces_rule_id,
    change: translateRuleChange(w.change),
  };
}

function translateAliasProposal(w: WireAliasProposal): AliasProposal {
  return {
    id: w.id,
    alias: w.alias,
    material: w.material,
    reason: w.reason,
    state: w.state,
    jevRead: translateJevRead(w.jev_read),
    changed: w.changed,
  };
}

function translateParentProposal(w: WireParentProposal): ParentProposal {
  return { id: w.id, name: w.name, children: [...w.children], state: w.state };
}

function translateCatchAllProposal(w: WireCatchAllProposal): CatchAllProposal {
  return {
    id: w.id,
    quote: w.quote,
    sourceUrl: w.source_url,
    state: w.state,
  };
}

function translateBatchReview(w: WireBatchDetail): BatchReview {
  return {
    id: w.id,
    origin: w.origin,
    source: translateSource(w.source),
    state: w.state,
    runState: w.run_state,
    modelId: w.model_id,
    promptVersion: w.prompt_version,
    startedAt: w.started_at,
    finishedAt: w.finished_at,
    rules: w.rules.map(translateRuleProposal),
    dropped: w.dropped.map(translateRuleProposal),
    aliases: w.aliases.map(translateAliasProposal),
    parents: w.parents.map(translateParentProposal),
    catchAlls: w.catch_alls.map(translateCatchAllProposal),
    replacedRuleIds: [...w.replaced_rule_ids],
    comparedWith: w.compared_with
      ? {
          startedAt: w.compared_with.started_at,
          state: w.compared_with.state,
          gone: w.compared_with.gone.map(translatePreviousRule),
        }
      : null,
  };
}

function translateLiveRule(w: WireLiveRule): LiveRule {
  return {
    id: w.id,
    material: w.material,
    materialSlug: w.material_slug,
    qualifier: w.qualifier,
    acceptedStatus: w.accepted_status,
    disposition: w.disposition,
    quote: w.quote,
    sourceUrl: w.source_url,
    steps: [...w.steps],
    effectiveFrom: w.effective_from,
    confidence: w.confidence,
    extractionId: w.extraction_id,
  };
}

function translateLiveRules(w: WireLiveRules): LiveRules {
  return { place: w.place, rules: w.rules.map(translateLiveRule) };
}

function translateCandidate(w: WireCandidate): SourceCandidate {
  return {
    id: w.id,
    url: w.url,
    title: w.title,
    state: w.state,
    official: w.official,
    layer: w.layer,
    domainClass: w.domain_class,
    trustWeight: w.trust_weight,
    refusal: w.refusal,
    foundAt: w.found_at,
  };
}

function translateCandidates(w: WireCandidates): SourceCandidates {
  return { place: w.place, candidates: w.candidates.map(translateCandidate) };
}

function toWireCorrection(c: RuleCorrection): WireRuleCorrection {
  return {
    accepted_status: c.acceptedStatus,
    disposition: c.disposition,
    qualifier: c.qualifier,
    effective_from: c.effectiveFrom,
    steps: [...c.steps],
    stated_support: c.statedSupport,
  };
}

// -- Fetch helpers ------------------------------------------------------------

export async function fetchBatches(): Promise<BatchSummary[]> {
  const { data, error, response } = await apiClient.GET("/admin/batches");
  if (!response.ok || error || !data) {
    throw new Error(`fetchBatches: HTTP ${response.status}`);
  }
  return data.batches.map(translateBatchSummary);
}

/** Null when there is no such batch, or the id is not a UUID. */
export async function fetchBatch(batchId: string): Promise<BatchReview | null> {
  const { data, error, response } = await apiClient.GET(
    "/admin/batches/{batch_id}",
    { params: { path: { batch_id: batchId } } },
  );
  if (response.status === 404 || response.status === 422) {
    return null;
  }
  if (!response.ok || error || !data) {
    throw new Error(`fetchBatch(${batchId}): HTTP ${response.status}`);
  }
  return translateBatchReview(data);
}

/** Null when there is no place with that slug. */
export async function fetchLiveRules(slug: string): Promise<LiveRules | null> {
  const { data, error, response } = await apiClient.GET(
    "/admin/jurisdictions/{jurisdiction_slug}/rules",
    { params: { path: { jurisdiction_slug: slug } } },
  );
  if (response.status === 404) {
    return null;
  }
  if (!response.ok || error || !data) {
    throw new Error(`fetchLiveRules(${slug}): HTTP ${response.status}`);
  }
  return translateLiveRules(data);
}

/** Null when there is no place with that slug. */
export async function fetchCandidates(
  slug: string,
): Promise<SourceCandidates | null> {
  const { data, error, response } = await apiClient.GET(
    "/admin/jurisdictions/{jurisdiction_slug}/candidates",
    { params: { path: { jurisdiction_slug: slug } } },
  );
  if (response.status === 404) {
    return null;
  }
  if (!response.ok || error || !data) {
    throw new Error(`fetchCandidates(${slug}): HTTP ${response.status}`);
  }
  return translateCandidates(data);
}

export type PlaceVerdict = WirePlaceReview["verdict"];

export interface PlaceTakes {
  kind: string;
  /** The names of the kind it holds for; every one when empty. */
  only: string[];
  limit: string | null;
  quote: string;
  sourceUrl: string;
}

export interface DropOffPlace {
  name: string;
  /** Stands for what the listing says; a review is sent with it. */
  mark: string;
  /** The city a home pickup serves; null for a site. */
  place: string | null;
  /** Null for a home pickup. */
  address: string | null;
  phone: string | null;
  who: string | null;
  fee: string | null;
  hours: string | null;
  takes: PlaceTakes[];
  /** The owner's last; of an older listing when `changed`. */
  review: { verdict: PlaceVerdict; note: string | null } | null;
  changed: boolean;
}

function translatePlace(wire: WirePlace): DropOffPlace {
  return {
    name: wire.name,
    mark: wire.mark,
    place: wire.place,
    address: wire.address,
    phone: wire.phone,
    who: wire.who,
    fee: wire.fee,
    hours: wire.hours,
    takes: wire.takes.map((takes) => ({
      kind: takes.kind,
      only: takes.only,
      limit: takes.limit,
      quote: takes.quote,
      sourceUrl: takes.source_url,
    })),
    review: wire.review && {
      verdict: wire.review.verdict,
      note: wire.review.note ?? null,
    },
    changed: wire.changed,
  };
}

export async function fetchDropOffPlaces(): Promise<DropOffPlace[]> {
  const { data, error, response } = await apiClient.GET(
    "/admin/drop-off-places",
  );
  if (!response.ok || error || !data) {
    throw new Error(`fetchDropOffPlaces: HTTP ${response.status}`);
  }
  return data.places.map(translatePlace);
}

// -- Review steps -------------------------------------------------------------

const ADMIN_ERRORS: ReadonlySet<string> = new Set<WireAdminError["error"]>([
  "not_found",
  "batch_wrong_state",
  "run_not_finished",
  "alias_not_rejected",
  "rule_not_pending",
  "rule_not_current",
  "approval_conflict",
  "not_anchored",
  "jev_unavailable",
  "candidate_not_listed",
  "place_changed",
  "registration_refused",
  "invalid_registration",
]);

function isAdminError(body: unknown): body is WireAdminError {
  return (
    typeof body === "object" &&
    body !== null &&
    "error" in body &&
    typeof body.error === "string" &&
    ADMIN_ERRORS.has(body.error)
  );
}

async function call<T>(
  step: string,
  send: () => Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<{ ok: true; data: T | undefined } | Refusal> {
  let outcome: { data?: T; error?: unknown; response: Response };
  try {
    outcome = await send();
  } catch (err) {
    console.error(`${step}: network error`, { message: String(err) });
    return { ok: false, error: "network_error", detail: null };
  }
  if (outcome.response.ok) {
    return { ok: true, data: outcome.data };
  }
  const body = outcome.error;
  if (isAdminError(body)) {
    console.warn(`${step}: refused`, {
      status: outcome.response.status,
      error: body.error,
    });
    return { ok: false, error: body.error, detail: body.detail ?? null };
  }
  if (outcome.response.status === 422) {
    console.warn(`${step}: input refused`, { status: 422 });
    return { ok: false, error: "invalid_input", detail: null };
  }
  console.error(`${step}: unexpected response`, {
    status: outcome.response.status,
  });
  return { ok: false, error: "internal_error", detail: null };
}

async function review(
  step: string,
  send: () => Promise<{ error?: unknown; response: Response }>,
): Promise<ReviewResult> {
  const result = await call(step, send);
  return result.ok ? { ok: true } : result;
}

/** Approval writes the aliases named in `analogies` marked as analogies (D72). */
export function sendApproveBatch(
  batchId: string,
  analogies: string[] = [],
): Promise<ReviewResult> {
  return review("sendApproveBatch", () =>
    apiClient.POST("/admin/batches/{batch_id}/approve", {
      params: { path: { batch_id: batchId } },
      body: { analogies },
    }),
  );
}

export function sendRejectRule(
  batchId: string,
  ruleId: string,
): Promise<ReviewResult> {
  return review("sendRejectRule", () =>
    apiClient.POST("/admin/batches/{batch_id}/rules/{rule_id}/reject", {
      params: { path: { batch_id: batchId, rule_id: ruleId } },
    }),
  );
}

export function sendRejectAlias(
  batchId: string,
  aliasId: string,
): Promise<ReviewResult> {
  return review("sendRejectAlias", () =>
    apiClient.POST("/admin/batches/{batch_id}/aliases/{alias_id}/reject", {
      params: { path: { batch_id: batchId, alias_id: aliasId } },
    }),
  );
}

export function sendApproveAlias(
  batchId: string,
  aliasId: string,
  analogy = false,
): Promise<ReviewResult> {
  return review("sendApproveAlias", () =>
    apiClient.POST("/admin/batches/{batch_id}/aliases/{alias_id}/approve", {
      params: { path: { batch_id: batchId, alias_id: aliasId } },
      body: { analogy },
    }),
  );
}

export function sendApproveRule(
  batchId: string,
  ruleId: string,
): Promise<ReviewResult> {
  return review("sendApproveRule", () =>
    apiClient.POST("/admin/batches/{batch_id}/rules/{rule_id}/approve", {
      params: { path: { batch_id: batchId, rule_id: ruleId } },
    }),
  );
}

export function sendRetireRule(ruleId: string): Promise<ReviewResult> {
  return review("sendRetireRule", () =>
    apiClient.POST("/admin/rules/{rule_id}/retire", {
      params: { path: { rule_id: ruleId } },
    }),
  );
}

export async function sendProposeCorrection(
  ruleId: string,
  correction: RuleCorrection,
): Promise<CorrectionResult> {
  const result = await call("sendProposeCorrection", () =>
    apiClient.POST("/admin/rules/{rule_id}/corrections", {
      params: { path: { rule_id: ruleId } },
      body: toWireCorrection(correction),
    }),
  );
  if (!result.ok) {
    return result;
  }
  if (!result.data) {
    console.error("sendProposeCorrection: success with no body");
    return { ok: false, error: "internal_error", detail: null };
  }
  return { ok: true, batch: translateBatchReview(result.data) };
}

export function sendApproveCandidate(
  candidateId: string,
  approval: CandidateApproval,
): Promise<ReviewResult> {
  const body: WireCandidateApproval = {
    region: approval.region,
    pages: approval.pages,
    drop_off: approval.dropOff,
    in_columns: approval.inColumns,
  };
  return review("sendApproveCandidate", () =>
    apiClient.POST("/admin/candidates/{candidate_id}/approve", {
      params: { path: { candidate_id: candidateId } },
      body,
    }),
  );
}

export function sendReviewPlace(
  { name, mark }: Pick<DropOffPlace, "name" | "mark">,
  verdict: PlaceVerdict,
  note: string,
): Promise<ReviewResult> {
  return review("sendReviewPlace", () =>
    apiClient.POST("/admin/drop-off-places/review", {
      body: { name, mark, verdict, note: note || null },
    }),
  );
}
