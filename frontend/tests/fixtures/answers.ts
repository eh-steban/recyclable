import type { components } from "@/lib/api/types";
import type {
  ItemAnswer,
  LayerStatement,
  Lookup,
  LookupResult,
  NotFound,
} from "@/lib/api/lookup";
import { DENVER_RECYCLING_URL } from "./citations";

type WireLayer = components["schemas"]["LayerWire"];
type WireAnswer = components["schemas"]["AnswerWire"];

const DENVER = { name: "Denver", slug: "denver-co-us" };
const ALUMINUM = { name: "Aluminum Cans", slug: "aluminum-cans" };

export function makeLayerStatement(
  overrides: Partial<LayerStatement> = {},
): LayerStatement {
  return {
    layer: "local",
    place: DENVER,
    material: ALUMINUM,
    status: "accepted",
    quote: "Aluminum cans are accepted curbside.",
    source: { title: "Denver Recycling Guide", url: DENVER_RECYCLING_URL },
    dateLabel: "effective",
    date: "2024-01-01",
    catchAll: false,
    action: {
      disposition: "recycling",
      preparationSteps: ["Rinse"],
      stepSources: [],
    },
    ...overrides,
  };
}

export function makeItemAnswer(
  overrides: Partial<ItemAnswer> = {},
): ItemAnswer {
  return {
    kind: "answer",
    place: DENVER,
    status: "accepted",
    decidingLayer: "local",
    layers: [makeLayerStatement()],
    action: {
      disposition: "recycling",
      preparationSteps: ["Rinse"],
      stepSources: [],
    },
    notes: [{ code: "hauler_may_differ" }],
    ...overrides,
  };
}

export function makeNotFound(closest: string[] = []): NotFound {
  return { kind: "not_found", closest };
}

/** Successful LookupResult wrapping a presentation lookup (AskBox tests). */
export function makeOkLookup(lookup: Lookup = makeItemAnswer()): LookupResult {
  return { ok: true, lookup };
}

export function makeWireLayer(overrides: Partial<WireLayer> = {}): WireLayer {
  return {
    layer: "local",
    place: DENVER,
    material: ALUMINUM,
    status: "accepted",
    quote: "Aluminum cans are accepted curbside.",
    source: { title: "Denver Recycling Guide", url: DENVER_RECYCLING_URL },
    date_label: "effective",
    date: "2024-01-01",
    catch_all: false,
    action: {
      disposition: "recycling",
      preparation_steps: ["Rinse"],
      step_sources: [],
    },
    ...overrides,
  };
}

export const WIRE_READING = {
  item: "aluminum can",
  layers: [],
  qualifiers: [],
  unrecognized: [],
};

export function makeWireAnswer(
  overrides: Partial<WireAnswer> = {},
): WireAnswer {
  return {
    kind: "answer",
    place: DENVER,
    status: "accepted",
    deciding_layer: "local",
    layers: [makeWireLayer()],
    action: {
      disposition: "recycling",
      preparation_steps: ["Rinse"],
      step_sources: [],
    },
    notes: [{ code: "hauler_may_differ" }],
    changed: null,
    reading: WIRE_READING,
    ...overrides,
  };
}
