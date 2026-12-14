"use server";

import { revalidatePath } from "next/cache";
import { headers } from "next/headers";
import {
  sendApproveAlias,
  sendApproveBatch,
  sendApproveCandidate,
  sendApproveRule,
  sendProposeCorrection,
  sendRejectAlias,
  sendRejectRule,
  sendRetireRule,
  type CandidateApproval,
  type CorrectionResult,
  type ReviewResult,
  type RuleCorrection,
} from "@/lib/api/admin";
import { isLocalHost } from "@/lib/admin/local-host";

async function requireLocal(): Promise<void> {
  if (!isLocalHost((await headers()).get("host"))) {
    throw new Error("admin actions are served to this machine only");
  }
}

function reread(batchId: string, result: ReviewResult): ReviewResult {
  if (result.ok) {
    revalidatePath(`/admin/ingestion/${batchId}`);
    revalidatePath("/admin/ingestion");
  }
  return result;
}

export async function approveBatch(
  batchId: string,
  analogies: string[] = [],
): Promise<ReviewResult> {
  await requireLocal();
  return reread(batchId, await sendApproveBatch(batchId, analogies));
}

export async function rejectRule(
  batchId: string,
  ruleId: string,
): Promise<ReviewResult> {
  await requireLocal();
  return reread(batchId, await sendRejectRule(batchId, ruleId));
}

export async function rejectAlias(
  batchId: string,
  aliasId: string,
): Promise<ReviewResult> {
  await requireLocal();
  return reread(batchId, await sendRejectAlias(batchId, aliasId));
}

export async function approveAlias(
  batchId: string,
  aliasId: string,
  analogy = false,
): Promise<ReviewResult> {
  await requireLocal();
  return reread(batchId, await sendApproveAlias(batchId, aliasId, analogy));
}

/** Approving a correction changes some place's live rules too. */
export async function approveRule(
  batchId: string,
  ruleId: string,
): Promise<ReviewResult> {
  await requireLocal();
  const result = reread(batchId, await sendApproveRule(batchId, ruleId));
  if (result.ok) {
    revalidatePath("/admin/ingestion/rules/[slug]", "page");
  }
  return result;
}

export async function retireRule(
  slug: string,
  ruleId: string,
): Promise<ReviewResult> {
  await requireLocal();
  const result = await sendRetireRule(ruleId);
  if (result.ok) {
    revalidatePath(`/admin/ingestion/rules/${slug}`);
  }
  return result;
}

/** The old rule stays current until the correction is approved (AC-87). */
export async function proposeCorrection(
  ruleId: string,
  correction: RuleCorrection,
): Promise<CorrectionResult> {
  await requireLocal();
  const result = await sendProposeCorrection(ruleId, correction);
  if (result.ok) {
    revalidatePath("/admin/ingestion");
  }
  return result;
}

/** Registers the candidate as a source; nothing is extracted yet (AC-100). */
export async function approveCandidate(
  candidateId: string,
  approval: CandidateApproval,
): Promise<ReviewResult> {
  await requireLocal();
  const result = await sendApproveCandidate(candidateId, approval);
  if (result.ok) {
    revalidatePath("/admin/ingestion/candidates");
  }
  return result;
}
