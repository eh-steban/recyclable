"use server";

import { revalidatePath } from "next/cache";
import {
  sendApproveAlias,
  sendApproveBatch,
  sendRejectAlias,
  sendRejectRule,
  type ReviewResult,
} from "@/lib/api/admin";

function reread(batchId: string, result: ReviewResult): ReviewResult {
  if (result.ok) {
    revalidatePath(`/admin/ingestion/${batchId}`);
    revalidatePath("/admin/ingestion");
  }
  return result;
}

export async function approveBatch(batchId: string): Promise<ReviewResult> {
  return reread(batchId, await sendApproveBatch(batchId));
}

export async function rejectRule(
  batchId: string,
  ruleId: string,
): Promise<ReviewResult> {
  return reread(batchId, await sendRejectRule(batchId, ruleId));
}

export async function rejectAlias(
  batchId: string,
  aliasId: string,
): Promise<ReviewResult> {
  return reread(batchId, await sendRejectAlias(batchId, aliasId));
}

export async function approveAlias(
  batchId: string,
  aliasId: string,
): Promise<ReviewResult> {
  return reread(batchId, await sendApproveAlias(batchId, aliasId));
}
