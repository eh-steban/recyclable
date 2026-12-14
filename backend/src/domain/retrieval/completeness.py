"""The last check before an answer leaves the server (AC-18, D29)."""

from collections.abc import Set

from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layered_answer import Layer, LayeredAnswer


def check_complete(
    answer: LayeredAnswer, covering: Set[Layer]
) -> LayeredAnswer | NoEvaluation:
    """The answer, or an INCOMPLETE_ANSWER refusal when a stated layer
    lacks its quote, source URL or date, a covering layer is not stated,
    or the deciding layer is not among the stated ones.

    `covering` holds the layers with a current rule of stated status: a
    rule of status `unknown` covers none (TR-13).
    """
    stated = {s.layer for s in answer.layers}
    grounded = all(
        s.quote and s.source is not None and s.source.url and s.date
        for s in answer.layers
    )
    if (
        not grounded
        or not covering <= stated
        or (
            answer.deciding_layer is not None
            and answer.deciding_layer not in stated
        )
    ):
        return NoEvaluation(reason=NoEvaluationReason.INCOMPLETE_ANSWER)
    return answer
