import { describe, it, expect, vi, beforeEach } from "vitest";

const { mockGET, mockPOST } = vi.hoisted(() => ({
  mockGET: vi.fn(),
  mockPOST: vi.fn(),
}));
vi.mock("@/lib/api/client", () => ({
  apiClient: { GET: mockGET, POST: mockPOST },
}));

import {
  fetchBatch,
  fetchBatches,
  sendApproveAlias,
  sendApproveBatch,
  sendRejectAlias,
  sendRejectRule,
} from "@/lib/api/admin";
import {
  BATCH_ID,
  makeWireAliasProposal,
  makeWireBatchDetail,
  makeWireBatchSummary,
  makeWireRuleProposal,
} from "@/tests/fixtures/batches";

function ok(data: unknown) {
  return { data, error: undefined, response: { ok: true, status: 200 } };
}

function refused(status: number, error: unknown) {
  return { data: undefined, error, response: { ok: false, status } };
}

describe("fetchBatches", () => {
  beforeEach(() => {
    mockGET.mockReset();
  });

  it("translates each batch and its counts", async () => {
    mockGET.mockResolvedValue(
      ok({
        batches: [
          makeWireBatchSummary({
            run_state: "finished",
            model_id: "claude-opus-5-5",
            counts: {
              rules: 90,
              failed: 2,
              dropped: 1,
              aliases: 30,
              parents: 1,
              catch_alls: 1,
            },
          }),
        ],
      }),
    );

    const batches = await fetchBatches();

    expect(batches).toHaveLength(1);
    expect(batches[0].runState).toBe("finished");
    expect(batches[0].modelId).toBe("claude-opus-5-5");
    expect(batches[0].counts.failed).toBe(2);
    expect(batches[0].counts.catchAlls).toBe(1);
  });

  it("keeps a demand batch's missing source as null", async () => {
    mockGET.mockResolvedValue(
      ok({
        batches: [makeWireBatchSummary({ origin: "demand", source: null })],
      }),
    );

    const batches = await fetchBatches();

    expect(batches[0].origin).toBe("demand");
    expect(batches[0].source).toBeNull();
  });

  it("throws on a server error", async () => {
    mockGET.mockResolvedValue(refused(500, { error: "internal_error" }));

    await expect(fetchBatches()).rejects.toThrow(/HTTP 500/);
  });
});

describe("fetchBatch", () => {
  beforeEach(() => {
    mockGET.mockReset();
  });

  it("translates rules with their qualifier, steps and Jev's read", async () => {
    mockGET.mockResolvedValue(
      ok(
        makeWireBatchDetail({
          rules: [
            makeWireRuleProposal({
              qualifier: "greasy",
              material_slug: null,
              source_url: "https://example.org/a",
              steps: [{ stated_support: "Rinse it", quote: "rinse cans" }],
              jev_read: {
                model: "jev-1.13.0",
                answers: [
                  {
                    question: "same_meaning",
                    choice: "yes",
                    probability: 0.93,
                  },
                ],
              },
              jev_failures: 1,
              replaces_rule_id: "00000000-0000-0000-0000-00000000aaaa",
            }),
          ],
          replaced_rule_ids: ["00000000-0000-0000-0000-00000000aaaa"],
        }),
      ),
    );

    const batch = await fetchBatch(BATCH_ID);
    const rule = batch?.rules[0];

    expect(rule?.qualifier).toBe("greasy");
    expect(rule?.materialSlug).toBeNull();
    expect(rule?.sourceUrl).toBe("https://example.org/a");
    expect(rule?.steps).toEqual([
      { statedSupport: "Rinse it", quote: "rinse cans" },
    ]);
    expect(rule?.jevRead?.answers[0]).toEqual({
      question: "same_meaning",
      choice: "yes",
      probability: 0.93,
    });
    expect(rule?.jevFailures).toBe(1);
    expect(rule?.replacesRuleId).toBe("00000000-0000-0000-0000-00000000aaaa");
    expect(batch?.replacedRuleIds).toEqual([
      "00000000-0000-0000-0000-00000000aaaa",
    ]);
  });

  it("translates dropped rules, aliases, parents and catch-alls", async () => {
    mockGET.mockResolvedValue(
      ok(
        makeWireBatchDetail({
          prompt_version: "extract_rules_v2",
          dropped: [makeWireRuleProposal({ state: "dropped", quote: null })],
          aliases: [makeWireAliasProposal({ state: "jev_rejected" })],
          parents: [
            {
              id: "00000000-0000-0000-0000-0000000000f1",
              name: "metal can",
              children: ["aluminum can", "steel can"],
              state: "pending",
            },
          ],
          catch_alls: [
            {
              id: "00000000-0000-0000-0000-0000000000c1",
              quote: null,
              source_url: "https://example.org/b",
              state: "pending",
            },
          ],
        }),
      ),
    );

    const batch = await fetchBatch(BATCH_ID);

    expect(batch?.promptVersion).toBe("extract_rules_v2");
    expect(batch?.dropped[0].quote).toBeNull();
    expect(batch?.aliases[0].state).toBe("jev_rejected");
    expect(batch?.parents[0].children).toEqual(["aluminum can", "steel can"]);
    expect(batch?.catchAlls[0]).toEqual({
      id: "00000000-0000-0000-0000-0000000000c1",
      quote: null,
      sourceUrl: "https://example.org/b",
      state: "pending",
    });
  });

  it("returns null for a batch the backend does not have", async () => {
    mockGET.mockResolvedValue(refused(404, { error: "not_found" }));

    await expect(fetchBatch(BATCH_ID)).resolves.toBeNull();
  });

  it("returns null for an id that is not a UUID", async () => {
    mockGET.mockResolvedValue(refused(422, { detail: [] }));

    await expect(fetchBatch("not-a-uuid")).resolves.toBeNull();
  });

  it("throws on a server error", async () => {
    mockGET.mockResolvedValue(refused(500, { error: "internal_error" }));

    await expect(fetchBatch(BATCH_ID)).rejects.toThrow(/HTTP 500/);
  });
});

describe("review steps", () => {
  beforeEach(() => {
    mockPOST.mockReset();
  });

  it("approves a batch at its route", async () => {
    mockPOST.mockResolvedValue(ok(makeWireBatchDetail({ state: "approved" })));

    const result = await sendApproveBatch(BATCH_ID);

    expect(result).toEqual({ ok: true });
    expect(mockPOST).toHaveBeenCalledWith("/admin/batches/{batch_id}/approve", {
      params: { path: { batch_id: BATCH_ID } },
    });
  });

  it("rejects a rule at its route", async () => {
    mockPOST.mockResolvedValue(ok(makeWireBatchDetail()));

    const result = await sendRejectRule(BATCH_ID, "rule-1");

    expect(result).toEqual({ ok: true });
    expect(mockPOST).toHaveBeenCalledWith(
      "/admin/batches/{batch_id}/rules/{rule_id}/reject",
      { params: { path: { batch_id: BATCH_ID, rule_id: "rule-1" } } },
    );
  });

  it("rejects an alias at its route", async () => {
    mockPOST.mockResolvedValue(ok(makeWireBatchDetail()));

    await sendRejectAlias(BATCH_ID, "alias-1");

    expect(mockPOST).toHaveBeenCalledWith(
      "/admin/batches/{batch_id}/aliases/{alias_id}/reject",
      { params: { path: { batch_id: BATCH_ID, alias_id: "alias-1" } } },
    );
  });

  it("approves an alias alone at its route", async () => {
    mockPOST.mockResolvedValue(ok(makeWireBatchDetail()));

    await sendApproveAlias(BATCH_ID, "alias-1");

    expect(mockPOST).toHaveBeenCalledWith(
      "/admin/batches/{batch_id}/aliases/{alias_id}/approve",
      { params: { path: { batch_id: BATCH_ID, alias_id: "alias-1" } } },
    );
  });

  it("carries the refusal code and detail of an approval conflict", async () => {
    mockPOST.mockResolvedValue(
      refused(409, {
        error: "approval_conflict",
        detail: "Denver, aluminum can, no effective date",
      }),
    );

    const result = await sendApproveBatch(BATCH_ID);

    expect(result).toEqual({
      ok: false,
      error: "approval_conflict",
      detail: "Denver, aluminum can, no effective date",
    });
  });

  it("carries batch_wrong_state with no detail as null", async () => {
    mockPOST.mockResolvedValue(refused(409, { error: "batch_wrong_state" }));

    const result = await sendRejectRule(BATCH_ID, "rule-1");

    expect(result).toEqual({
      ok: false,
      error: "batch_wrong_state",
      detail: null,
    });
  });

  it("reports an unexpected body as internal_error", async () => {
    mockPOST.mockResolvedValue(refused(500, "Internal Server Error"));

    const result = await sendApproveBatch(BATCH_ID);

    expect(result).toEqual({
      ok: false,
      error: "internal_error",
      detail: null,
    });
  });

  it("reports a network failure as network_error", async () => {
    mockPOST.mockRejectedValue(new TypeError("fetch failed"));

    const result = await sendApproveBatch(BATCH_ID);

    expect(result).toEqual({ ok: false, error: "network_error", detail: null });
  });
});
