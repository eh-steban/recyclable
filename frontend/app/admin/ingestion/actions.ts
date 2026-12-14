"use server";

import { revalidatePath } from "next/cache";
import { headers } from "next/headers";
import {
  sendApproveAlias,
  sendApproveBatch,
  sendRejectAlias,
  sendRejectRule,
  type ReviewResult,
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

export async function approveBatch(batchId: string): Promise<ReviewResult> {
  await requireLocal();
  return reread(batchId, await sendApproveBatch(batchId));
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
): Promise<ReviewResult> {
  await requireLocal();
  return reread(batchId, await sendApproveAlias(batchId, aliasId));
}
