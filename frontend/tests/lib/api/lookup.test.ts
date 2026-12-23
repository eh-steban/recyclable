import { describe, it, expect, vi, beforeEach } from "vitest";

const { mockPOST } = vi.hoisted(() => ({ mockPOST: vi.fn() }));
vi.mock("@/lib/api/client", () => ({
  apiClient: { POST: mockPOST },
}));

import { fetchLookup, translateLookup } from "@/lib/api/lookup";
import {
  WIRE_READING,
  makeWireAnswer,
  makeWireLayer,
} from "@/tests/fixtures/answers";

describe("translateLookup -- answer", () => {
  it("maps layer snake_case to camelCase", () => {
    const lookup = translateLookup(
      makeWireAnswer({
        layers: [
          makeWireLayer({
            date_label: "verified_on",
            date: "2025-06-01",
            catch_all: true,
            action: {
              disposition: "trash",
              preparation_steps: ["Bag it"],
              step_sources: [],
            },
          }),
        ],
      }),
    );

    if (lookup.kind !== "answer") throw new Error("expected an answer");
    const [layer] = lookup.layers;
    expect(layer.dateLabel).toBe("verified_on");
    expect(layer.date).toBe("2025-06-01");
    expect(layer.catchAll).toBe(true);
    expect(layer.action).toEqual({
      disposition: "trash",
      preparationSteps: ["Bag it"],
      stepSources: [],
    });
  });

  it("maps the deciding layer, action and notes", () => {
    const lookup = translateLookup(
      makeWireAnswer({
        deciding_layer: null,
        action: null,
        notes: [{ code: "options", layer: "local" }],
      }),
    );

    if (lookup.kind !== "answer") throw new Error("expected an answer");
    expect(lookup.decidingLayer).toBeNull();
    expect(lookup.action).toBeNull();
    expect(lookup.notes).toEqual([{ code: "options", layer: "local" }]);
  });
});

describe("translateLookup -- other kinds", () => {
  it("keeps the closest items on not_found", () => {
    expect(
      translateLookup({
        kind: "not_found",
        reading: WIRE_READING,
        closest: ["Aluminum Cans"],
      }),
    ).toEqual({ kind: "not_found", closest: ["Aluminum Cans"] });
  });

  it("keeps the reason on a refusal", () => {
    expect(
      translateLookup({
        kind: "refusal",
        reason: "out_of_jurisdiction",
        reading: WIRE_READING,
      }),
    ).toEqual({ kind: "refusal", reason: "out_of_jurisdiction" });
  });

  it("translates each candidate's own answer", () => {
    const lookup = translateLookup({
      kind: "candidates",
      place: { name: "Denver", slug: "denver-co-us" },
      reading: WIRE_READING,
      candidates: [
        {
          material: { name: "Plastic Bags", slug: "plastic-bags" },
          qualifier: null,
          answer: {
            kind: "answer",
            place: { name: "Denver", slug: "denver-co-us" },
            status: "rejected",
            deciding_layer: "local",
            layers: [makeWireLayer({ catch_all: true })],
            action: null,
            notes: [],
            changed: null,
          },
        },
      ],
    });

    if (lookup.kind !== "candidates") throw new Error("expected candidates");
    const [candidate] = lookup.candidates;
    expect(candidate.material.name).toBe("Plastic Bags");
    if (candidate.answer.kind !== "answer") throw new Error("expected answer");
    expect(candidate.answer.decidingLayer).toBe("local");
    expect(candidate.answer.layers[0].catchAll).toBe(true);
  });

  it("keeps the places on place_candidates", () => {
    const places = [{ name: "Denver", slug: "denver-co-us" }];
    expect(
      translateLookup({
        kind: "place_candidates",
        reason: "ambiguous_place",
        reading: WIRE_READING,
        places,
      }),
    ).toEqual({ kind: "place_candidates", places });
  });
});

describe("fetchLookup", () => {
  beforeEach(() => {
    mockPOST.mockReset();
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("posts the item and location to /lookup", async () => {
    mockPOST.mockResolvedValue({
      response: { status: 200 },
      data: makeWireAnswer(),
      error: undefined,
    });

    const result = await fetchLookup({ item: "can", location: "Denver" });

    expect(mockPOST).toHaveBeenCalledWith("/lookup", {
      body: { item: "can", location: "Denver" },
    });
    expect(result.ok).toBe(true);
  });

  it("returns the error code on a 400", async () => {
    mockPOST.mockResolvedValue({
      response: { status: 400 },
      data: undefined,
      error: { error: "item_too_long" },
    });

    const result = await fetchLookup({ item: "x", location: "Denver" });

    expect(result).toEqual({ ok: false, error: "item_too_long" });
    expect(console.error).toHaveBeenCalled();
  });

  it("returns network_error when the request throws", async () => {
    mockPOST.mockRejectedValue(new Error("ECONNREFUSED"));

    const result = await fetchLookup({ item: "can", location: "Denver" });

    expect(result).toEqual({ ok: false, error: "network_error" });
  });
});
