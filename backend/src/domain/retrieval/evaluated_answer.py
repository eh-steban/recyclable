"""EvaluatedAnswer and NoEvaluation Values.

EvaluatedAnswer is what the answer audit record stores (D70);
NoEvaluation is also the item lookup's refusal, with its reason.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from src.domain.retrieval.item_verdict import ItemVerdict

# ---------------------------------------------------------------------------
# EvaluatedAnswer -- LLM produced a grounded verdict
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EvaluatedAnswer:
    """A grounded answer produced by the LLM and validated.

    verdict: the domain verdict (Accepted | Refused | NotCovered | Conflicted).
             Citations are carried by the verdict itself (INV-PROD-001).
    recommended_action: short actionable text (<= 500 characters on wire).
    retrieved_source_urls: the grounding allow-list (INV-LLM-002) -- the URL
               set behind the retrieved rules, of which citations must be a
               subset.
    clarifying_question: non-None when material normalization was ambiguous.
    """

    verdict: ItemVerdict
    recommended_action: str
    confidence: str  # 'high' | 'medium' | 'low'
    retrieved_source_urls: frozenset[str]
    preparation_steps: tuple[str, ...] = field(default_factory=tuple)
    do_not_do: tuple[str, ...] = field(default_factory=tuple)
    clarifying_question: str | None = None


# ---------------------------------------------------------------------------
# NoEvaluation -- retrieval refused before or after LLM call
# ---------------------------------------------------------------------------


class NoEvaluationReason(StrEnum):
    """Reason the retrieval service could not produce an evaluated answer."""

    OUT_OF_JURISDICTION = "out_of_jurisdiction"
    NO_EVIDENCE = "no_evidence"
    VALIDATOR_REJECTED = "validator_rejected"
    LLM_REJECTED = "llm_rejected"
    UNCERTAIN_MATERIAL = "uncertain_material"
    AMBIGUOUS_MATERIAL = "ambiguous_material"
    STATUS_NOT_STATED = "status_not_stated"
    INCOMPLETE_ANSWER = "incomplete_answer"
    UNCOVERED_QUALIFIER = "uncovered_qualifier"
    AMBIGUOUS_PLACE = "ambiguous_place"


@dataclass(frozen=True, slots=True)
class NoEvaluation:
    """The retrieval service refused to evaluate this query.

    reason explains why:
    - OUT_OF_JURISDICTION: the location is no Colorado place.
    - AMBIGUOUS_PLACE: the location is a ZIP spanning several places;
      the lookup lists them as PlaceCandidates, never a NoEvaluation
      (AC-35, D22).
    - NO_EVIDENCE: no current rule covers the item.
    - STATUS_NOT_STATED: every current rule on the item's matched
      materials states accepted status UNKNOWN: the source names the item
      but not whether it is taken (D69).
    - INCOMPLETE_ANSWER: the assembled layered answer lacks a quote,
      source or date for a layer it states, or a layer that covers the
      item: the stored data cannot ground it (AC-18, D29, D66).
    - VALIDATOR_REJECTED: model answered, but GroundingValidator
      hard-blocked the response (parse failure, schema mismatch, or
      grounding-citation violation). The model produced output.
    - LLM_REJECTED: the Sonnet call itself failed -- timeout, network
      error, 4xx/5xx after retry exhaustion. No model output to validate.
      Per INV-PROD-004, this reason -- not VALIDATOR_REJECTED -- is the
      correct domain shape for Anthropic unavailability.
    - UNCOVERED_QUALIFIER: a word of the item is a known qualifier, and
      no current rule on the item's matched material names it (AC-30,
      D71).
    - UNCERTAIN_MATERIAL: normalizer could not classify the material;
      `closest` names the most similar materials (AC-31).
    - AMBIGUOUS_MATERIAL: normalizer matched multiple candidate materials.
      (Distinct from the rule-level `Conflicted` ItemVerdict, which means
      sources disagree on a retrieved rule -- a different layer, surfaced
      by ingestion, not this reason.)

    `clarifying_question` is set on the material-level paths
    (UNCERTAIN_MATERIAL, AMBIGUOUS_MATERIAL) so the UI can ask the user to
    pick or rephrase. Other reasons leave it None.
    """

    reason: NoEvaluationReason
    recommended_action: str = ""
    clarifying_question: str | None = None
    closest: tuple[str, ...] = ()
