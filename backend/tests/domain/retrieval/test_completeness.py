"""check_complete: an answer missing a stated layer's grounding, or a
covering layer, becomes a refusal (AC-18, AC-52, AC-53, D29)."""

import dataclasses
from datetime import date

from src.domain.knowledge_base.rule import AcceptedStatus
from src.domain.retrieval.completeness import check_complete
from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layered_answer import (
    Action,
    AnswerStatus,
    DateLabel,
    Layer,
    LayeredAnswer,
    LayerStatement,
    MaterialRef,
    PlaceRef,
    SourceRef,
    StepCitation,
)

DENVER = PlaceRef(name="Denver", slug="denver-co-us")
COLORADO = PlaceRef(name="Colorado", slug="colorado-us")
INCOMPLETE = NoEvaluation(reason=NoEvaluationReason.INCOMPLETE_ANSWER)


def _statement(
    layer: Layer, place: PlaceRef, status: AcceptedStatus
) -> LayerStatement:
    return LayerStatement(
        layer=layer,
        place=place,
        material=MaterialRef(name="aluminum can", slug="aluminum-can"),
        status=status,
        quote="Aluminum cans",
        source=SourceRef(title="Guide", url=f"https://{place.slug}.gov"),
        date_label=DateLabel.VERIFIED_ON,
        date=date(2026, 11, 2),
        catch_all=False,
        action=Action(disposition="recycling"),
    )


LOCAL_ACCEPTS = _statement(Layer.LOCAL, DENVER, AcceptedStatus.ACCEPTED)
STATE_ACCEPTS = _statement(Layer.STATE, COLORADO, AcceptedStatus.ACCEPTED)
BOTH = frozenset({Layer.LOCAL, Layer.STATE})


def _decided(*layers: LayerStatement) -> LayeredAnswer:
    return LayeredAnswer(
        place=DENVER,
        status=AnswerStatus.ACCEPTED,
        deciding_layer=Layer.LOCAL,
        layers=layers,
        action=Action(disposition="recycling"),
    )


def test_complete_answer_passes_through_unchanged() -> None:
    answer = _decided(LOCAL_ACCEPTS, STATE_ACCEPTS)

    assert check_complete(answer, BOTH) is answer


def test_layer_without_date_becomes_refusal() -> None:
    undated = dataclasses.replace(STATE_ACCEPTS, date_label=None, date=None)

    assert check_complete(_decided(LOCAL_ACCEPTS, undated), BOTH) == (
        INCOMPLETE
    )


def test_layer_without_quote_or_source_becomes_refusal() -> None:
    unquoted = dataclasses.replace(LOCAL_ACCEPTS, quote=None)
    unsourced = dataclasses.replace(LOCAL_ACCEPTS, source=None)

    assert check_complete(_decided(unquoted, STATE_ACCEPTS), BOTH) == (
        INCOMPLETE
    )
    assert check_complete(_decided(unsourced, STATE_ACCEPTS), BOTH) == (
        INCOMPLETE
    )


def test_disagreeing_answer_missing_a_layer_becomes_refusal() -> None:
    conflicted = LayeredAnswer(
        place=DENVER,
        status=AnswerStatus.CONFLICTED,
        deciding_layer=None,
        layers=(LOCAL_ACCEPTS,),
        action=None,
    )

    assert check_complete(conflicted, BOTH) == INCOMPLETE


def test_agreeing_answer_missing_a_layer_becomes_refusal() -> None:
    assert check_complete(_decided(LOCAL_ACCEPTS), BOTH) == INCOMPLETE


def test_deciding_layer_not_among_its_layers_becomes_refusal() -> None:
    answer = _decided(STATE_ACCEPTS)

    assert check_complete(answer, frozenset({Layer.STATE})) == INCOMPLETE


def test_a_borrowed_step_with_no_page_is_refused() -> None:
    page = SourceRef(title="FAQ", url="https://denver.gov/faq")

    def answer(source: SourceRef | None) -> LayeredAnswer:
        action = Action(
            "recycling", ("Empty it.",), (StepCitation("Empty it.", source),)
        )
        return dataclasses.replace(_decided(LOCAL_ACCEPTS), action=action)

    covering = frozenset({Layer.LOCAL})
    assert check_complete(answer(page), covering) == answer(page)
    assert check_complete(answer(None), covering) == INCOMPLETE
