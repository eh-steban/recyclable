import "server-only";

export type { Citation } from "./citation";

export type {
  Jurisdiction,
  JurisdictionPage,
  MaterialSummary,
} from "./jurisdiction";
export { DENVER_SLUG, fetchJurisdictionPage } from "./jurisdiction";

export type { MaterialDetail, MaterialPage, Rule } from "./material";
export { fetchMaterialPage } from "./material";

export type {
  Action,
  Candidate,
  ItemAnswer,
  LayerStatement,
  Lookup,
  LookupInput,
  LookupResult,
  Note,
  Refusal,
} from "./lookup";
export { fetchLookup } from "./lookup";

export type {
  AliasProposal,
  BatchReview,
  BatchSummary,
  CatchAllProposal,
  ComparedWith,
  DropOffPlace,
  JevRead,
  LiveRule,
  LiveRules,
  ParentProposal,
  PlaceTakes,
  PlaceVerdict,
  PreviousRule,
  ReviewResult,
  RuleChange,
  RuleCorrection,
  RuleProposal,
  SourceCandidate,
} from "./admin";
export {
  fetchBatch,
  fetchBatches,
  fetchCandidates,
  fetchDropOffPlaces,
  fetchLiveRules,
} from "./admin";
