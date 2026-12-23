"""Disagreeing rules on one layer: the safer step and options (D58, D68)."""

import uuid
from datetime import UTC, date, datetime

from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition
from src.domain.knowledge_base.source import SourceDocument, SourceId
from src.domain.retrieval.disagreement import SAFER_STEP_ORDER, resolve_layer
from src.domain.retrieval.evaluated_answer import NoEvaluation
from src.domain.retrieval.layer_selection import select_layers
from src.domain.retrieval.layered_answer import (
    Action,
    AnswerStatus,
    Layer,
    LayeredAnswer,
    LayerRules,
    MatchedRule,
    Note,
    NoteCode,
    PlaceRef,
)
from tests.utils.builders.knowledge_base import (
    make_material,
    make_rule,
    make_source_document,
)

DENVER = PlaceRef(name="Denver", slug="denver-co-us")
COLORADO = PlaceRef(name="Colorado", slug="colorado-us")
DENVER_ID = JurisdictionId(uuid.uuid4())
GUIDE = make_source_document(
    jurisdiction_id=DENVER_ID,
    url="https://denvergov.org/guide",
    title="Recycling Guide",
    fetched_at=datetime(2026, 11, 2, tzinfo=UTC),
)
FLYER = make_source_document(
    jurisdiction_id=DENVER_ID,
    url="https://denvergov.org/flyer",
    title="Cart Flyer",
    fetched_at=datetime(2026, 11, 3, tzinfo=UTC),
)
SOURCES: dict[SourceId, SourceDocument] = {GUIDE.id: GUIDE, FLYER.id: FLYER}
BOX = make_material(slug="pizza-box", canonical_name="pizza box")


def _denver(
    status: AcceptedStatus,
    disposition: Disposition,
    source: SourceDocument,
    quote: str,
    effective_from: date,
    preparation_steps: tuple[str, ...] = (),
) -> MatchedRule:
    rule = make_rule(
        jurisdiction_id=DENVER_ID,
        material_id=BOX.id,
        source_document_id=source.id,
        accepted_status=status,
        disposition=disposition,
        source_quote=quote,
        effective_from=effective_from,
        preparation_steps=preparation_steps,
    )
    return MatchedRule(rule=rule, material=BOX)


def _answer(*local: MatchedRule) -> LayeredAnswer:
    result = select_layers(
        LayerRules(place=DENVER, rules=local),
        LayerRules(place=COLORADO, rules=()),
        None,
        True,
        "https://denvergov.org/311",
        SOURCES,
        date(2026, 12, 14),
    )
    assert not isinstance(result, NoEvaluation), result
    return result


ACCEPTED_IN_GUIDE = _denver(
    AcceptedStatus.ACCEPTED,
    Disposition.CURBSIDE_RECYCLE,
    GUIDE,
    "Pizza boxes",
    date(2026, 1, 1),
)
REJECTED_IN_FLYER = _denver(
    AcceptedStatus.REJECTED,
    Disposition.COMPOST,
    FLYER,
    "Greasy pizza boxes go in compost",
    date(2026, 6, 1),
)


def test_disagreeing_rules_both_travel() -> None:
    answer = _answer(ACCEPTED_IN_GUIDE, REJECTED_IN_FLYER)

    assert {
        (s.layer, s.quote, s.source.url if s.source else None)
        for s in answer.layers
    } == {
        (Layer.LOCAL, "Pizza boxes", "https://denvergov.org/guide"),
        (
            Layer.LOCAL,
            "Greasy pizza boxes go in compost",
            "https://denvergov.org/flyer",
        ),
    }


def test_safer_step_selects_the_action() -> None:
    rejected = _answer(ACCEPTED_IN_GUIDE, REJECTED_IN_FLYER)
    conditional = _answer(
        ACCEPTED_IN_GUIDE,
        _denver(
            AcceptedStatus.CONDITIONAL,
            Disposition.DROPOFF,
            FLYER,
            "Clean pizza boxes only, at drop-off",
            date(2026, 6, 1),
        ),
    )

    assert SAFER_STEP_ORDER == (
        AcceptedStatus.REJECTED,
        AcceptedStatus.CONDITIONAL,
        AcceptedStatus.ACCEPTED,
    )
    assert rejected.status is AnswerStatus.REJECTED
    assert rejected.action == Action(disposition="compost")
    assert conditional.status is AnswerStatus.CONDITIONAL
    assert conditional.action == Action(disposition="drop-off")


def test_followed_tiebreak_is_noted() -> None:
    answer = _answer(ACCEPTED_IN_GUIDE, REJECTED_IN_FLYER)

    assert answer.notes == (
        Note(NoteCode.TIEBREAK_FOLLOWED, rule="safer_step", layer=Layer.LOCAL),
    )


def test_same_status_different_dispositions_shows_both_and_picks_neither() -> (
    None
):
    dropoff = _denver(
        AcceptedStatus.ACCEPTED,
        Disposition.DROPOFF,
        FLYER,
        "Pizza boxes at the drop-off center",
        date(2026, 6, 1),
    )

    answer = _answer(ACCEPTED_IN_GUIDE, dropoff)

    assert answer.status is AnswerStatus.ACCEPTED
    assert answer.deciding_layer is Layer.LOCAL
    assert answer.action is None
    assert {(s.quote, s.action) for s in answer.layers} == {
        ("Pizza boxes", Action(disposition="recycling")),
        ("Pizza boxes at the drop-off center", Action(disposition="drop-off")),
    }
    assert answer.notes == (Note(NoteCode.OPTIONS, layer=Layer.LOCAL),)


def test_tied_rules_at_the_safer_status_are_options() -> None:
    trash = _denver(
        AcceptedStatus.REJECTED,
        Disposition.LANDFILL,
        GUIDE,
        "Pizza boxes go in the trash",
        date(2026, 2, 1),
    )

    answer = _answer(ACCEPTED_IN_GUIDE, REJECTED_IN_FLYER, trash)

    assert answer.status is AnswerStatus.REJECTED
    assert answer.action is None
    assert set(answer.notes) == {
        Note(NoteCode.TIEBREAK_FOLLOWED, rule="safer_step", layer=Layer.LOCAL),
        Note(NoteCode.OPTIONS, layer=Layer.LOCAL),
    }
    assert len(answer.layers) == 3


def test_preparation_steps_alone_are_not_a_disagreement() -> None:
    rinse = _denver(
        AcceptedStatus.ACCEPTED,
        Disposition.CURBSIDE_RECYCLE,
        FLYER,
        "Pizza boxes, flattened",
        date(2026, 6, 1),
        preparation_steps=("Flatten the box",),
    )

    answer = _answer(ACCEPTED_IN_GUIDE, rinse)
    resolution = resolve_layer((ACCEPTED_IN_GUIDE.rule, rinse.rule), {})

    assert answer.notes == ()
    assert answer.action == Action(
        disposition="recycling", preparation_steps=("Flatten the box",)
    )
    assert resolution.tiebreak_followed is False
    assert resolution.options is False
