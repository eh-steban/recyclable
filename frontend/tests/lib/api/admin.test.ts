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
  fetchCandidates,
  fetchLiveRules,
  sendApproveCandidate,
  sendApproveAlias,
  sendApproveBatch,
  sendApproveRule,
  sendProposeCorrection,
  sendRejectAlias,
  sendRejectRule,
  sendRetireRule,
  sendReviewPlace,
} from "@/lib/api/admin";
import {
  BATCH_ID,
  SOURCE_URL,
  makeWireAliasProposal,
  makeWireBatchDetail,
  makeWireBatchSummary,
  makeWireRuleProposal,
} from "@/tests/fixtures/batches";
import {
  LIVE_RULE_ID,
  PLACE_SLUG,
  makeWireLiveRule,
} from "@/tests/fixtures/live-rules";
import {
  CANDIDATE_ID,
  PLACE_NAME,
  makeWireCandidate,
} from "@/tests/fixtures/candidates";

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
              steps: [
                {
                  stated_support: "Rinse it",
                  quote: "rinse cans",
                  source_url: null,
                },
              ],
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
      { statedSupport: "Rinse it", quote: "rinse cans", sourceUrl: null },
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

  it("translates what changed since the previous batch", async () => {
    const previous = {
      material: "tray",
      qualifier: null,
      quote: "Trays",
      accepted_status: "rejected",
      disposition: "landfill",
      steps: [{ stated_support: "Rinse it", quote: null, source_url: null }],
      effective_from: "2027-01-01",
    };
    mockGET.mockResolvedValue(
      ok(
        makeWireBatchDetail({
          rules: [
            makeWireRuleProposal({
              change: { previous, differences: ["answer"] },
            }),
          ],
          aliases: [makeWireAliasProposal({ changed: true })],
          compared_with: {
            id: BATCH_ID,
            started_at: "2026-12-12T09:00:00Z",
            state: "retired",
            gone: [previous],
          },
        }),
      ),
    );

    const batch = await fetchBatch(BATCH_ID);

    const translated = {
      material: "tray",
      qualifier: null,
      quote: "Trays",
      acceptedStatus: "rejected",
      disposition: "landfill",
      steps: [{ statedSupport: "Rinse it", quote: null, sourceUrl: null }],
      effectiveFrom: "2027-01-01",
    };
    expect(batch?.rules[0].change).toEqual({
      previous: translated,
      differences: ["answer"],
    });
    expect(batch?.aliases[0].changed).toBe(true);
    expect(batch?.comparedWith).toEqual({
      startedAt: "2026-12-12T09:00:00Z",
      state: "retired",
      gone: [translated],
    });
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
      body: { analogies: [] },
    });
  });

  it("posts the checked ids as analogies", async () => {
    mockPOST.mockResolvedValue(ok(makeWireBatchDetail({ state: "approved" })));

    await sendApproveBatch(BATCH_ID, ["alias-1", "alias-2"]);

    expect(mockPOST).toHaveBeenCalledWith("/admin/batches/{batch_id}/approve", {
      params: { path: { batch_id: BATCH_ID } },
      body: { analogies: ["alias-1", "alias-2"] },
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
      {
        params: { path: { batch_id: BATCH_ID, alias_id: "alias-1" } },
        body: { analogy: false },
      },
    );
  });

  it("posts analogy true when an alias is approved as an analogy", async () => {
    mockPOST.mockResolvedValue(ok(makeWireBatchDetail()));

    await sendApproveAlias(BATCH_ID, "alias-1", true);

    expect(mockPOST).toHaveBeenCalledWith(
      "/admin/batches/{batch_id}/aliases/{alias_id}/approve",
      {
        params: { path: { batch_id: BATCH_ID, alias_id: "alias-1" } },
        body: { analogy: true },
      },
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

describe("fetchLiveRules", () => {
  beforeEach(() => {
    mockGET.mockReset();
  });

  it("translates the place and each current rule", async () => {
    mockGET.mockResolvedValue(
      ok({
        place: "City and County of Denver",
        rules: [
          makeWireLiveRule({
            qualifier: "greasy",
            steps: ["All items should be empty."],
            effective_from: "2027-01-01",
            confidence: "low",
            extraction_id: null,
          }),
        ],
      }),
    );

    const live = await fetchLiveRules(PLACE_SLUG);

    expect(mockGET).toHaveBeenCalledWith(
      "/admin/jurisdictions/{jurisdiction_slug}/rules",
      { params: { path: { jurisdiction_slug: PLACE_SLUG } } },
    );
    expect(live?.place).toBe("City and County of Denver");
    expect(live?.rules[0]).toEqual({
      id: LIVE_RULE_ID,
      material: "aluminum can",
      materialSlug: "aluminum-cans",
      qualifier: "greasy",
      acceptedStatus: "accepted",
      disposition: "curbside_recycle",
      quote: "Aluminum beverage cans",
      sourceUrl: SOURCE_URL,
      steps: ["All items should be empty."],
      effectiveFrom: "2027-01-01",
      confidence: "low",
      extractionId: null,
    });
  });

  it("returns null for a place the backend does not have", async () => {
    mockGET.mockResolvedValue(refused(404, { error: "not_found" }));

    await expect(fetchLiveRules("nowhere")).resolves.toBeNull();
  });

  it("throws on a server error", async () => {
    mockGET.mockResolvedValue(refused(500, { error: "internal_error" }));

    await expect(fetchLiveRules(PLACE_SLUG)).rejects.toThrow(/HTTP 500/);
  });
});

describe("rule-by-rule steps", () => {
  beforeEach(() => {
    mockPOST.mockReset();
  });

  it("approves one rule at its route", async () => {
    mockPOST.mockResolvedValue(ok(makeWireBatchDetail()));

    const result = await sendApproveRule(BATCH_ID, "rule-1");

    expect(result).toEqual({ ok: true });
    expect(mockPOST).toHaveBeenCalledWith(
      "/admin/batches/{batch_id}/rules/{rule_id}/approve",
      { params: { path: { batch_id: BATCH_ID, rule_id: "rule-1" } } },
    );
  });

  it("carries rule_not_pending when the rule is already decided", async () => {
    mockPOST.mockResolvedValue(refused(409, { error: "rule_not_pending" }));

    const result = await sendApproveRule(BATCH_ID, "rule-1");

    expect(result).toEqual({
      ok: false,
      error: "rule_not_pending",
      detail: null,
    });
  });

  it("retires a live rule at its route", async () => {
    mockPOST.mockResolvedValue(
      ok({ place: "City and County of Denver", rules: [] }),
    );

    const result = await sendRetireRule(LIVE_RULE_ID);

    expect(result).toEqual({ ok: true });
    expect(mockPOST).toHaveBeenCalledWith("/admin/rules/{rule_id}/retire", {
      params: { path: { rule_id: LIVE_RULE_ID } },
    });
  });

  it("carries rule_not_current when the rule is already retired", async () => {
    mockPOST.mockResolvedValue(refused(409, { error: "rule_not_current" }));

    const result = await sendRetireRule(LIVE_RULE_ID);

    expect(result).toEqual({
      ok: false,
      error: "rule_not_current",
      detail: null,
    });
  });
});

describe("sendProposeCorrection", () => {
  const correction = {
    acceptedStatus: "accepted" as const,
    disposition: "curbside_recycle" as const,
    qualifier: null,
    effectiveFrom: null,
    steps: ["Rinse the can."],
    statedSupport: "Aluminum cans are accepted in the purple cart.",
  };

  beforeEach(() => {
    mockPOST.mockReset();
  });

  it("posts the correction in the wire shape", async () => {
    mockPOST.mockResolvedValue(
      ok(makeWireBatchDetail({ origin: "correction" })),
    );

    await sendProposeCorrection(LIVE_RULE_ID, {
      ...correction,
      qualifier: "greasy",
      effectiveFrom: "2027-01-01",
    });

    expect(mockPOST).toHaveBeenCalledWith(
      "/admin/rules/{rule_id}/corrections",
      {
        params: { path: { rule_id: LIVE_RULE_ID } },
        body: {
          accepted_status: "accepted",
          disposition: "curbside_recycle",
          qualifier: "greasy",
          effective_from: "2027-01-01",
          steps: ["Rinse the can."],
          stated_support: "Aluminum cans are accepted in the purple cart.",
        },
      },
    );
  });

  it("returns the correction batch with its found quote and Jev's read", async () => {
    mockPOST.mockResolvedValue(
      ok(
        makeWireBatchDetail({
          origin: "correction",
          rules: [
            makeWireRuleProposal({
              quote: "Aluminum cans go in the purple cart",
              state: "failed",
              jev_read: {
                model: "jev-1.13.0",
                answers: [
                  { question: "same_meaning", choice: "no", probability: 0.71 },
                ],
              },
              replaces_rule_id: LIVE_RULE_ID,
            }),
          ],
        }),
      ),
    );

    const result = await sendProposeCorrection(LIVE_RULE_ID, correction);

    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.batch.id).toBe(BATCH_ID);
    expect(result.batch.rules[0].quote).toBe(
      "Aluminum cans go in the purple cart",
    );
    expect(result.batch.rules[0].state).toBe("failed");
    expect(result.batch.rules[0].jevRead?.answers[0].choice).toBe("no");
    expect(result.batch.rules[0].replacesRuleId).toBe(LIVE_RULE_ID);
  });

  it("carries not_anchored when no passage is close to the support", async () => {
    mockPOST.mockResolvedValue(refused(422, { error: "not_anchored" }));

    const result = await sendProposeCorrection(LIVE_RULE_ID, correction);

    expect(result).toEqual({ ok: false, error: "not_anchored", detail: null });
  });

  it("carries jev_unavailable when Jev did not answer", async () => {
    mockPOST.mockResolvedValue(refused(503, { error: "jev_unavailable" }));

    const result = await sendProposeCorrection(LIVE_RULE_ID, correction);

    expect(result).toEqual({
      ok: false,
      error: "jev_unavailable",
      detail: null,
    });
  });

  it("reports a body the backend refused as invalid_input", async () => {
    mockPOST.mockResolvedValue(
      refused(422, {
        detail: [{ loc: ["body", "stated_support"], msg: "too short" }],
      }),
    );

    const result = await sendProposeCorrection(LIVE_RULE_ID, {
      ...correction,
      statedSupport: "",
    });

    expect(result).toEqual({ ok: false, error: "invalid_input", detail: null });
  });

  it("reports a network failure as network_error", async () => {
    mockPOST.mockRejectedValue(new TypeError("fetch failed"));

    const result = await sendProposeCorrection(LIVE_RULE_ID, correction);

    expect(result).toEqual({ ok: false, error: "network_error", detail: null });
  });
});

describe("fetchCandidates", () => {
  beforeEach(() => {
    mockGET.mockReset();
  });

  it("translates the place and each candidate in the backend's order", async () => {
    mockGET.mockResolvedValue(
      ok({
        place: PLACE_NAME,
        candidates: [
          makeWireCandidate(),
          makeWireCandidate({
            id: "c2",
            url: "https://hauler.example/recycling",
            title: null,
            official: false,
            domain_class: "hauler",
            trust_weight: 2,
          }),
        ],
      }),
    );

    const candidates = await fetchCandidates(PLACE_SLUG);

    expect(mockGET).toHaveBeenCalledWith(
      "/admin/jurisdictions/{jurisdiction_slug}/candidates",
      { params: { path: { jurisdiction_slug: PLACE_SLUG } } },
    );
    expect(candidates?.place).toBe(PLACE_NAME);
    expect(candidates?.candidates.map((c) => c.id)).toEqual([
      CANDIDATE_ID,
      "c2",
    ]);
    expect(candidates?.candidates[0]).toMatchObject({
      official: true,
      layer: "local",
      domainClass: "gov",
      trustWeight: 3,
      foundAt: "2026-12-13T09:00:00Z",
    });
    expect(candidates?.candidates[1].title).toBeNull();
  });

  it("keeps a refused candidate's reason and its missing sort as null", async () => {
    mockGET.mockResolvedValue(
      ok({
        place: PLACE_NAME,
        candidates: [
          makeWireCandidate({
            state: "refused",
            official: null,
            layer: null,
            domain_class: null,
            trust_weight: null,
            refusal: "resolves to a private address",
          }),
        ],
      }),
    );

    const candidates = await fetchCandidates(PLACE_SLUG);

    expect(candidates?.candidates[0]).toMatchObject({
      state: "refused",
      official: null,
      layer: null,
      domainClass: null,
      trustWeight: null,
      refusal: "resolves to a private address",
    });
  });

  it("returns null for a place the backend does not have", async () => {
    mockGET.mockResolvedValue(refused(404, { error: "not_found" }));

    expect(await fetchCandidates("nowhere")).toBeNull();
  });

  it("throws on a server error", async () => {
    mockGET.mockResolvedValue(refused(500, "Internal Server Error"));

    await expect(fetchCandidates(PLACE_SLUG)).rejects.toThrow("HTTP 500");
  });
});

describe("sendApproveCandidate", () => {
  beforeEach(() => {
    mockPOST.mockReset();
  });

  it("posts the region and pages at the candidate's route", async () => {
    mockPOST.mockResolvedValue(
      ok({
        place: PLACE_NAME,
        candidates: [makeWireCandidate({ state: "approved" })],
      }),
    );

    const result = await sendApproveCandidate(CANDIDATE_ID, {
      region: "Colorado",
      dropOff: true,
      inColumns: true,
      pages: "102-106",
    });

    expect(result).toEqual({ ok: true });
    expect(mockPOST).toHaveBeenCalledWith(
      "/admin/candidates/{candidate_id}/approve",
      {
        params: { path: { candidate_id: CANDIDATE_ID } },
        body: {
          region: "Colorado",
          pages: "102-106",
          drop_off: true,
          in_columns: true,
        },
      },
    );
  });

  it("carries candidate_not_listed when the candidate is already decided", async () => {
    mockPOST.mockResolvedValue(refused(409, { error: "candidate_not_listed" }));

    const result = await sendApproveCandidate(CANDIDATE_ID, {
      region: "Colorado",
      dropOff: true,
      inColumns: true,
      pages: null,
    });

    expect(result).toEqual({
      ok: false,
      error: "candidate_not_listed",
      detail: null,
    });
  });

  it("carries the detail of a refused registration", async () => {
    mockPOST.mockResolvedValue(
      refused(409, {
        error: "registration_refused",
        detail: "the document belongs to Boulder",
      }),
    );

    const result = await sendApproveCandidate(CANDIDATE_ID, {
      region: "Colorado",
      dropOff: true,
      inColumns: true,
      pages: null,
    });

    expect(result).toEqual({
      ok: false,
      error: "registration_refused",
      detail: "the document belongs to Boulder",
    });
  });

  it("carries invalid_registration for a bad page range", async () => {
    mockPOST.mockResolvedValue(
      refused(422, {
        error: "invalid_registration",
        detail: "pages must be a page or a range",
      }),
    );

    const result = await sendApproveCandidate(CANDIDATE_ID, {
      region: "Colorado",
      dropOff: true,
      inColumns: true,
      pages: "abc",
    });

    expect(result).toEqual({
      ok: false,
      error: "invalid_registration",
      detail: "pages must be a page or a range",
    });
  });
});

describe("sendReviewPlace", () => {
  it("posts the review with the mark of what was shown", async () => {
    mockPOST.mockReset();
    mockPOST.mockResolvedValue(ok({ places: [] }));

    await sendReviewPlace({ name: "Depot", mark: "m1" }, "right", "");

    expect(mockPOST).toHaveBeenCalledWith("/admin/drop-off-places/review", {
      body: { name: "Depot", mark: "m1", verdict: "right", note: null },
    });
  });
});
