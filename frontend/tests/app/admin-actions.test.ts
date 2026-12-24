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
  sendApproveRule: vi.fn(),
  sendRetireRule: vi.fn(),
  sendProposeCorrection: vi.fn(),
  sendApproveCandidate: vi.fn(),
  sendReviewPlace: vi.fn(),
}));

import { revalidatePath } from "next/cache";
import {
  sendApproveAlias,
  sendApproveBatch,
  sendApproveCandidate,
  sendApproveRule,
  sendProposeCorrection,
  sendRejectAlias,
  sendRejectRule,
  sendRetireRule,
  sendReviewPlace,
} from "@/lib/api/admin";
import {
  approveAlias,
  approveBatch,
  approveCandidate,
  approveRule,
  proposeCorrection,
  rejectAlias,
  rejectRule,
  retireRule,
} from "@/app/admin/ingestion/actions";
import { reviewPlace } from "@/app/admin/drop-off/actions";
import { BATCH_ID, makeBatchReview } from "@/tests/fixtures/batches";
import { LIVE_RULE_ID, PLACE_SLUG } from "@/tests/fixtures/live-rules";
import { CANDIDATE_ID } from "@/tests/fixtures/candidates";

const CORRECTION = {
  acceptedStatus: "accepted" as const,
  disposition: "curbside_recycle" as const,
  qualifier: null,
  effectiveFrom: null,
  steps: [],
  statedSupport: "Aluminum cans are accepted in the purple cart.",
};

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
    expect(sendApproveBatch).toHaveBeenCalledWith(BATCH_ID, []);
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

    expect(sendApproveAlias).toHaveBeenCalledWith(BATCH_ID, "alias-1", false);
    expect(revalidatePath).toHaveBeenCalledWith(`/admin/ingestion/${BATCH_ID}`);
  });

  it("passes the checked ids with a batch approval", async () => {
    vi.mocked(sendApproveBatch).mockResolvedValue({ ok: true });

    await approveBatch(BATCH_ID, ["alias-1"]);

    expect(sendApproveBatch).toHaveBeenCalledWith(BATCH_ID, ["alias-1"]);
  });

  it("approves an alias as an analogy", async () => {
    vi.mocked(sendApproveAlias).mockResolvedValue({ ok: true });

    await approveAlias(BATCH_ID, "alias-1", true);

    expect(sendApproveAlias).toHaveBeenCalledWith(BATCH_ID, "alias-1", true);
  });
});

describe("rule-by-rule actions", () => {
  beforeEach(() => {
    vi.mocked(revalidatePath).mockReset();
    host.value = "localhost:3000";
  });

  it.each([
    ["approveRule", () => approveRule(BATCH_ID, "rule-1"), sendApproveRule],
    ["retireRule", () => retireRule(PLACE_SLUG, LIVE_RULE_ID), sendRetireRule],
    [
      "proposeCorrection",
      () => proposeCorrection(LIVE_RULE_ID, CORRECTION),
      sendProposeCorrection,
    ],
  ] as const)(
    "%s refuses a request addressed to another host",
    async (_name, action, send) => {
      host.value = "attacker.example";
      vi.mocked(send).mockClear();

      await expect(action()).rejects.toThrow("this machine only");
      expect(send).not.toHaveBeenCalled();
    },
  );

  it("approves one rule and re-reads its batch and the live rules", async () => {
    vi.mocked(sendApproveRule).mockResolvedValue({ ok: true });

    const result = await approveRule(BATCH_ID, "rule-1");

    expect(result).toEqual({ ok: true });
    expect(sendApproveRule).toHaveBeenCalledWith(BATCH_ID, "rule-1");
    expect(revalidatePath).toHaveBeenCalledWith(`/admin/ingestion/${BATCH_ID}`);
    expect(revalidatePath).toHaveBeenCalledWith(
      "/admin/ingestion/rules/[slug]",
      "page",
    );
  });

  it("retires a rule and re-reads the place's live rules", async () => {
    vi.mocked(sendRetireRule).mockResolvedValue({ ok: true });

    const result = await retireRule(PLACE_SLUG, LIVE_RULE_ID);

    expect(result).toEqual({ ok: true });
    expect(sendRetireRule).toHaveBeenCalledWith(LIVE_RULE_ID);
    expect(revalidatePath).toHaveBeenCalledWith(
      `/admin/ingestion/rules/${PLACE_SLUG}`,
    );
  });

  it("re-reads nothing when retiring is refused", async () => {
    vi.mocked(sendRetireRule).mockResolvedValue({
      ok: false,
      error: "rule_not_current",
      detail: null,
    });

    const result = await retireRule(PLACE_SLUG, LIVE_RULE_ID);

    expect(result).toEqual({
      ok: false,
      error: "rule_not_current",
      detail: null,
    });
    expect(revalidatePath).not.toHaveBeenCalled();
  });

  it("proposes a correction and lists its new batch", async () => {
    const batch = makeBatchReview({ origin: "correction" });
    vi.mocked(sendProposeCorrection).mockResolvedValue({ ok: true, batch });

    const result = await proposeCorrection(LIVE_RULE_ID, CORRECTION);

    expect(result).toEqual({ ok: true, batch });
    expect(sendProposeCorrection).toHaveBeenCalledWith(
      LIVE_RULE_ID,
      CORRECTION,
    );
    expect(revalidatePath).toHaveBeenCalledWith("/admin/ingestion");
  });

  it("re-reads nothing when a correction is not anchored", async () => {
    vi.mocked(sendProposeCorrection).mockResolvedValue({
      ok: false,
      error: "not_anchored",
      detail: null,
    });

    const result = await proposeCorrection(LIVE_RULE_ID, CORRECTION);

    expect(result).toEqual({ ok: false, error: "not_anchored", detail: null });
    expect(revalidatePath).not.toHaveBeenCalled();
  });
});

describe("source candidate actions", () => {
  const APPROVAL = {
    region: "Colorado",
    pages: null,
    dropOff: false,
    inColumns: false,
  };

  beforeEach(() => {
    vi.mocked(revalidatePath).mockReset();
    host.value = "localhost:3000";
  });

  it("refuses an approval addressed to another host", async () => {
    host.value = "attacker.example";
    vi.mocked(sendApproveCandidate).mockClear();

    await expect(approveCandidate(CANDIDATE_ID, APPROVAL)).rejects.toThrow(
      "this machine only",
    );
    expect(sendApproveCandidate).not.toHaveBeenCalled();
  });

  it("approves a candidate and re-reads the candidate list", async () => {
    vi.mocked(sendApproveCandidate).mockResolvedValue({ ok: true });

    const result = await approveCandidate(CANDIDATE_ID, APPROVAL);

    expect(result).toEqual({ ok: true });
    expect(sendApproveCandidate).toHaveBeenCalledWith(CANDIDATE_ID, APPROVAL);
    expect(revalidatePath).toHaveBeenCalledWith("/admin/ingestion/candidates");
  });

  it("re-reads nothing when registration is refused", async () => {
    vi.mocked(sendApproveCandidate).mockResolvedValue({
      ok: false,
      error: "registration_refused",
      detail: "the document belongs to Boulder",
    });

    const result = await approveCandidate(CANDIDATE_ID, APPROVAL);

    expect(result).toEqual({
      ok: false,
      error: "registration_refused",
      detail: "the document belongs to Boulder",
    });
    expect(revalidatePath).not.toHaveBeenCalled();
  });
});

describe("reviewPlace", () => {
  const place = { name: "Depot", mark: "m1" };

  beforeEach(() => {
    vi.mocked(revalidatePath).mockReset();
    vi.mocked(sendReviewPlace).mockReset();
    host.value = "localhost:3000";
  });

  it("refuses a review addressed to another host", async () => {
    host.value = "attacker.example";

    await expect(reviewPlace(place, "right", "")).rejects.toThrow(
      "this machine only",
    );
    expect(sendReviewPlace).not.toHaveBeenCalled();
  });

  it("re-reads the places after a review", async () => {
    vi.mocked(sendReviewPlace).mockResolvedValue({ ok: true });

    await reviewPlace(place, "wrong", "Closed");

    expect(sendReviewPlace).toHaveBeenCalledWith(place, "wrong", "Closed");
    expect(revalidatePath).toHaveBeenCalledWith("/admin/drop-off");
  });

  it("leaves the page alone when the review is refused", async () => {
    const refusal = {
      ok: false,
      error: "place_changed",
      detail: null,
    } as const;
    vi.mocked(sendReviewPlace).mockResolvedValue(refusal);

    expect(await reviewPlace(place, "right", "")).toEqual(refusal);
    expect(revalidatePath).not.toHaveBeenCalled();
  });
});
