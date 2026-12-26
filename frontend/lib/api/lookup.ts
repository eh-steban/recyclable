/**
 * No `server-only` guard here: the presentation types must be importable
 * by client components via `import type`. fetchLookup uses the
 * server-only apiClient and is called only from the Server Action in
 * app/ask/actions.ts.
 *
 * Contract: private/specs/contracts/item-answer.md (`POST /lookup`).
 */

import { apiClient } from "./client";
import type { components, operations } from "./types";

type Schemas = components["schemas"];
type WireLookupOk = operations["lookup_lookup_post"]["responses"][200];
type WireLookup = WireLookupOk["content"]["application/json"];
type WireLayer = Schemas["LayerWire"];
type WireAction = Schemas["ActionWire"];
type WireAnswerBody = Schemas["AnswerBodyWire"];
type WireCandidates = Extract<WireLookup, { kind: "candidates" }>;
type WireCandidate = WireCandidates["candidates"][number];

// -- Presentation-context types -------------------------------------------

export type LayerName = Schemas["Layer"];

interface Place {
  name: string;
  slug: string;
}

interface Material {
  name: string;
  slug: string;
}

export interface Action {
  disposition: WireAction["disposition"];
  preparationSteps: string[];
  /** The page of each step quoted from another page than the rule's own. */
  stepSources: StepSource[];
}

interface StepSource {
  step: string;
  source: { title: string; url: string };
}

/** One covering layer's statement: its own quote, source and dated label. */
export interface LayerStatement {
  layer: LayerName;
  place: Place;
  material: Material | null;
  status: WireLayer["status"];
  quote: string;
  source: { title: string; url: string };
  dateLabel: Schemas["DateLabel"];
  date: string;
  catchAll: boolean;
  action: Action | null;
}

export type Note =
  | { code: "not_confirmed" }
  | { code: "state_requires_collection"; by: string }
  | { code: "city_help"; url: string }
  | { code: "program_may_differ" }
  | { code: "left_to_city" }
  | { code: "hauler_may_differ" }
  | { code: "tiebreak_followed"; layer: LayerName }
  | { code: "options"; layer: LayerName }
  | { code: "unverified_word"; word: string }
  | { code: "basis"; material: Material };

export interface ItemAnswer {
  kind: "answer";
  place: Place;
  status: Schemas["AnswerStatus"];
  decidingLayer: LayerName | null;
  layers: LayerStatement[];
  action: Action | null;
  notes: Note[];
}

export interface Refusal {
  kind: "refusal";
  reason: Schemas["NoEvaluationReason"];
}

export interface Candidate {
  material: Material;
  qualifier: string | null;
  answer: ItemAnswer | Refusal;
}

interface Candidates {
  kind: "candidates";
  place: Place;
  candidates: Candidate[];
}

interface PlaceCandidates {
  kind: "place_candidates";
  places: Place[];
}

export interface NotFound {
  kind: "not_found";
  closest: string[];
}

export type Lookup =
  ItemAnswer | Candidates | PlaceCandidates | NotFound | Refusal;

export interface LookupInput {
  item: string;
  location: string;
}

export type LookupResult =
  { ok: true; lookup: Lookup } | { ok: false; error: string };

// -- Translation ----------------------------------------------------------

function translateAction(w: WireAction | null): Action | null {
  return (
    w && {
      disposition: w.disposition,
      preparationSteps: w.preparation_steps,
      stepSources: w.step_sources,
    }
  );
}

export function translateLayer(w: WireLayer): LayerStatement {
  return {
    layer: w.layer,
    place: w.place,
    material: w.material,
    status: w.status,
    quote: w.quote,
    source: w.source,
    dateLabel: w.date_label,
    date: w.date,
    catchAll: w.catch_all,
    action: translateAction(w.action),
  };
}

function translateNote(w: WireAnswerBody["notes"][number]): Note {
  switch (w.code) {
    case "state_requires_collection":
      return { code: w.code, by: w.by };
    case "city_help":
      return { code: w.code, url: w.url };
    case "tiebreak_followed":
    case "options":
      return { code: w.code, layer: w.layer };
    case "unverified_word":
      return { code: w.code, word: w.word };
    case "basis":
      return { code: w.code, material: w.material };
    case "not_confirmed":
    case "program_may_differ":
    case "left_to_city":
    case "hauler_may_differ":
      return { code: w.code };
    default:
      return unreachable(w);
  }
}

function translateAnswer(w: WireAnswerBody): ItemAnswer {
  return {
    kind: "answer",
    place: w.place,
    status: w.status,
    decidingLayer: w.deciding_layer,
    layers: w.layers.map(translateLayer),
    action: translateAction(w.action),
    notes: w.notes.map(translateNote),
  };
}

function translateCandidate(w: WireCandidate): Candidate {
  return {
    material: w.material,
    qualifier: w.qualifier,
    answer:
      w.answer.kind === "refusal"
        ? { kind: "refusal", reason: w.answer.reason }
        : translateAnswer(w.answer),
  };
}

export function translateLookup(w: WireLookup): Lookup {
  switch (w.kind) {
    case "answer":
      return translateAnswer(w);
    case "candidates":
      return {
        kind: "candidates",
        place: w.place,
        candidates: w.candidates.map(translateCandidate),
      };
    case "place_candidates":
      return { kind: "place_candidates", places: w.places };
    case "not_found":
      return { kind: "not_found", closest: w.closest };
    case "refusal":
      return { kind: "refusal", reason: w.reason };
    default:
      return unreachable(w);
  }
}

function unreachable(w: never): never {
  throw new Error(`unknown wire shape: ${JSON.stringify(w)}`);
}

// -- Fetch helper ---------------------------------------------------------

export async function fetchLookup(input: LookupInput): Promise<LookupResult> {
  let result;
  try {
    result = await apiClient.POST("/lookup", {
      body: { item: input.item, location: input.location },
    });
  } catch (err) {
    console.error("fetchLookup: network error", { message: String(err) });
    return { ok: false, error: "network_error" };
  }

  const { response, data, error } = result;
  if (response.status === 200 && data) {
    return { ok: true, lookup: translateLookup(data) };
  }

  console.error("fetchLookup: non-200 response", { status: response.status });
  return {
    ok: false,
    error: (error as { error?: string } | undefined)?.error ?? "internal_error",
  };
}
