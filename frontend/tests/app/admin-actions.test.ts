import { describe, it, expect, vi, beforeEach } from "vitest";

vi.mock("next/cache", () => ({ revalidatePath: vi.fn() }));
const host = vi.hoisted(() => ({ value: "localhost:3000" as string | null }));
vi.mock("next/headers", () => ({
  headers: async () => new Headers(host.value ? { host: host.value } : {}),
}));
vi.mock("@/lib/api/admin", () => ({
  sendApproveBatch: vi.fn(),
  sendRejectRule: vi.fn(),
  sendRejectAlias: vi.fn(),
  sendApproveAlias: vi.fn(),
}));

import { revalidatePath } from "next/cache";
import {
  sendApproveAlias,
  sendApproveBatch,
  sendRejectAlias,
  sendRejectRule,
} from "@/lib/api/admin";
import {
  approveAlias,
  approveBatch,
  rejectAlias,
  rejectRule,
} from "@/app/admin/ingestion/actions";
import { BATCH_ID } from "@/tests/fixtures/batches";

describe("admin review actions", () => {
  beforeEach(() => {
    vi.mocked(revalidatePath).mockReset();
    host.value = "localhost:3000";
  });

  it("refuses an action addressed to another host", async () => {
    host.value = "attacker.example";
    vi.mocked(sendApproveBatch).mockClear();

    await expect(approveBatch(BATCH_ID)).rejects.toThrow("this machine only");
    expect(sendApproveBatch).not.toHaveBeenCalled();
  });

  it("re-reads the batch and the list after an approval", async () => {
    vi.mocked(sendApproveBatch).mockResolvedValue({ ok: true });

    const result = await approveBatch(BATCH_ID);

    expect(result).toEqual({ ok: true });
    expect(sendApproveBatch).toHaveBeenCalledWith(BATCH_ID);
    expect(revalidatePath).toHaveBeenCalledWith(`/admin/ingestion/${BATCH_ID}`);
    expect(revalidatePath).toHaveBeenCalledWith("/admin/ingestion");
  });

  it("returns a refusal and re-reads nothing", async () => {
    vi.mocked(sendRejectRule).mockResolvedValue({
      ok: false,
      error: "batch_wrong_state",
      detail: null,
    });

    const result = await rejectRule(BATCH_ID, "rule-1");

    expect(result).toEqual({
      ok: false,
      error: "batch_wrong_state",
      detail: null,
    });
    expect(sendRejectRule).toHaveBeenCalledWith(BATCH_ID, "rule-1");
    expect(revalidatePath).not.toHaveBeenCalled();
  });

  it("rejects an alias", async () => {
    vi.mocked(sendRejectAlias).mockResolvedValue({ ok: true });

    await rejectAlias(BATCH_ID, "alias-1");

    expect(sendRejectAlias).toHaveBeenCalledWith(BATCH_ID, "alias-1");
    expect(revalidatePath).toHaveBeenCalledWith(`/admin/ingestion/${BATCH_ID}`);
  });

  it("approves an alias by itself", async () => {
    vi.mocked(sendApproveAlias).mockResolvedValue({ ok: true });

    await approveAlias(BATCH_ID, "alias-1");

    expect(sendApproveAlias).toHaveBeenCalledWith(BATCH_ID, "alias-1");
    expect(revalidatePath).toHaveBeenCalledWith(`/admin/ingestion/${BATCH_ID}`);
  });
});
