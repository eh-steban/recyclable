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
type WireAliasProposal = components["schemas"]["AliasProposalWire"];
type WireParentProposal = components["schemas"]["ParentProposalWire"];
type WireCatchAllProposal = components["schemas"]["CatchAllProposalWire"];
type WireJevRead = components["schemas"]["JevReadWire"];
type WireAdminError = components["schemas"]["AdminErrorWire"];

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
}

export interface AliasProposal {
  id: string;
  alias: string;
  material: string;
  reason: string;
  /** 'pending' | 'jev_rejected' | 'rejected' | 'approved' */
  state: string;
  jevRead: JevRead | null;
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
}

type ReviewError = WireAdminError["error"] | "network_error" | "internal_error";

/** Outcome of one review step; the page re-reads the batch on success. */
export type ReviewResult =
  { ok: true } | { ok: false; error: ReviewError; detail: string | null };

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
    steps: w.steps.map((s) => ({
      statedSupport: s.stated_support,
      quote: s.quote,
    })),
    effectiveFrom: w.effective_from,
    state: w.state,
    jevRead: translateJevRead(w.jev_read),
    jevFailures: w.jev_failures,
    replacesRuleId: w.replaces_rule_id,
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

// -- Review steps -------------------------------------------------------------

const ADMIN_ERRORS: ReadonlySet<string> = new Set<WireAdminError["error"]>([
  "not_found",
  "batch_wrong_state",
  "run_not_finished",
  "alias_not_rejected",
  "approval_conflict",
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

async function review(
  step: string,
  send: () => Promise<{ error?: unknown; response: Response }>,
): Promise<ReviewResult> {
  let outcome: { error?: unknown; response: Response };
  try {
    outcome = await send();
  } catch (err) {
    console.error(`${step}: network error`, { message: String(err) });
    return { ok: false, error: "network_error", detail: null };
  }
  if (outcome.response.ok) {
    return { ok: true };
  }
  const body = outcome.error;
  if (isAdminError(body)) {
    console.warn(`${step}: refused`, {
      status: outcome.response.status,
      error: body.error,
    });
    return { ok: false, error: body.error, detail: body.detail ?? null };
  }
  console.error(`${step}: unexpected response`, {
    status: outcome.response.status,
  });
  return { ok: false, error: "internal_error", detail: null };
}

export function sendApproveBatch(batchId: string): Promise<ReviewResult> {
  return review("sendApproveBatch", () =>
    apiClient.POST("/admin/batches/{batch_id}/approve", {
      params: { path: { batch_id: batchId } },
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
): Promise<ReviewResult> {
  return review("sendApproveAlias", () =>
    apiClient.POST("/admin/batches/{batch_id}/aliases/{alias_id}/approve", {
      params: { path: { batch_id: batchId, alias_id: aliasId } },
    }),
  );
}
