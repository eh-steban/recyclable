"""select_layers: Layer selection, the dated label and the action (S2)."""

import uuid
from datetime import UTC, date, datetime

import pytest

from src.domain.knowledge_base.catch_all import CatchAllLine
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import Material
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition
from src.domain.knowledge_base.source import SourceDocument, SourceId
from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layer_selection import (
    STATE_LIST_REQUIRED_FROM,
    select_layers,
)
from src.domain.retrieval.layered_answer import (
    Action,
    AnswerStatus,
    DateLabel,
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
BOULDER = PlaceRef(name="Boulder", slug="boulder-co-us")
DENVER_ID = JurisdictionId(uuid.uuid4())
COLORADO_ID = JurisdictionId(uuid.uuid4())
HELP = "https://denvergov.org/311"
BEFORE_2030 = date(2026, 12, 14)
FROM_2030 = date(2030, 1, 1)

DENVER_PAGE = make_source_document(
    jurisdiction_id=DENVER_ID,
    url="https://denvergov.org/recycle",
    title="Denver Recycles",
    fetched_at=datetime(2026, 11, 2, 8, 0, tzinfo=UTC),
)
STATE_LIST = make_source_document(
    jurisdiction_id=COLORADO_ID,
    url="https://cdphe.colorado.gov/list",
    title="Statewide Recyclable Materials List",
    fetched_at=datetime(2026, 10, 1, 8, 0, tzinfo=UTC),
    effective_date=date(2026, 1, 1),
)
SOURCES: dict[SourceId, SourceDocument] = {
    DENVER_PAGE.id: DENVER_PAGE,
    STATE_LIST.id: STATE_LIST,
}
CAN = make_material(slug="aluminum-can", canonical_name="aluminum can")
METAL = make_material(slug="metal-containers", canonical_name="Metal cans")
DENVER_CATCH_ALL = CatchAllLine(
    id=uuid.uuid4(),
    source_document_id=DENVER_PAGE.id,
    quote="If it is not on this list, put it in the trash.",
    batch_id=uuid.uuid4(),
)


def _local(
    status: AcceptedStatus,
    disposition: Disposition = Disposition.CURBSIDE_RECYCLE,
    quote: str = "Aluminum cans",
    material: Material = CAN,
    preparation_steps: tuple[str, ...] = (),
    effective_from: date | None = None,
) -> MatchedRule:
    rule = make_rule(
        jurisdiction_id=DENVER_ID,
        material_id=material.id,
        source_document_id=DENVER_PAGE.id,
        accepted_status=status,
        disposition=disposition,
        source_quote=quote,
        preparation_steps=preparation_steps,
        effective_from=effective_from,
    )
    return MatchedRule(rule=rule, material=material)


def _state(
    status: AcceptedStatus,
    disposition: Disposition = Disposition.CURBSIDE_RECYCLE,
    quote: str = "Metal cans (aluminum, steel)",
) -> MatchedRule:
    rule = make_rule(
        jurisdiction_id=COLORADO_ID,
        material_id=METAL.id,
        source_document_id=STATE_LIST.id,
        accepted_status=status,
        disposition=disposition,
        source_quote=quote,
    )
    return MatchedRule(rule=rule, material=METAL)


def _select(
    local: tuple[MatchedRule, ...],
    state: tuple[MatchedRule, ...],
    *,
    catch_all: CatchAllLine | None = None,
    place_has_rules: bool = True,
    today: date = BEFORE_2030,
) -> LayeredAnswer | NoEvaluation:
    return select_layers(
        LayerRules(place=DENVER, rules=local),
        LayerRules(place=COLORADO, rules=state),
        catch_all,
        place_has_rules,
        HELP,
        SOURCES,
        today,
    )


def _select_without_local_layer(
    state: MatchedRule, today: date = BEFORE_2030
) -> LayeredAnswer:
    """Boulder: a Colorado city with no stored place, so no local layer."""
    return _answer(
        select_layers(
            LayerRules(place=BOULDER, rules=()),
            LayerRules(place=COLORADO, rules=(state,)),
            None,
            False,
            None,
            SOURCES,
            today,
        )
    )


def _answer(result: LayeredAnswer | NoEvaluation) -> LayeredAnswer:
    assert isinstance(result, LayeredAnswer), result
    return result


def test_local_rule_decides_with_state_layer_beneath() -> None:
    answer = _answer(
        _select(
            (_local(AcceptedStatus.ACCEPTED),),
            (_state(AcceptedStatus.ACCEPTED),),
        )
    )

    assert answer.place == DENVER
    assert answer.status is AnswerStatus.ACCEPTED
    assert answer.deciding_layer is Layer.LOCAL
    local, state = answer.layers
    assert (local.layer, local.place, local.quote) == (
        Layer.LOCAL,
        DENVER,
        "Aluminum cans",
    )
    assert local.material is not None
    assert local.material.slug == "aluminum-can"
    assert local.source is not None
    assert local.source.url == "https://denvergov.org/recycle"
    assert (state.layer, state.place, state.quote) == (
        Layer.STATE,
        COLORADO,
        "Metal cans (aluminum, steel)",
    )
    assert state.material is not None
    assert state.material.slug == "metal-containers"
    assert state.source is not None
    assert state.source.title == "Statewide Recyclable Materials List"
    assert answer.notes == ()


def test_state_list_item_denver_silent_is_not_confirmed() -> None:
    answer = _answer(
        _select(
            (),
            (_state(AcceptedStatus.ACCEPTED),),
            catch_all=DENVER_CATCH_ALL,
        )
    )

    assert answer.status is AnswerStatus.NOT_CONFIRMED
    assert answer.deciding_layer is None
    assert answer.action is None
    assert set(answer.notes) == {
        Note(NoteCode.NOT_CONFIRMED),
        Note(NoteCode.STATE_REQUIRES_COLLECTION, by=STATE_LIST_REQUIRED_FROM),
        Note(NoteCode.CITY_HELP, url=HELP),
    }
    assert [s.layer for s in answer.layers] == [Layer.LOCAL, Layer.STATE]


def test_catch_all_alone_is_neither_refusal_nor_rejection() -> None:
    answer = _answer(
        _select(
            (),
            (_state(AcceptedStatus.ACCEPTED),),
            catch_all=DENVER_CATCH_ALL,
        )
    )

    catch_all = answer.layers[0]
    assert catch_all.catch_all is True
    assert catch_all.quote == DENVER_CATCH_ALL.quote
    assert catch_all.status is None
    assert catch_all.material is None
    assert answer.status is not AnswerStatus.REJECTED
    assert all(s.status is not AcceptedStatus.REJECTED for s in answer.layers)


def test_city_option_item_denver_silent_is_not_collected() -> None:
    answer = _answer(
        _select(
            (),
            (_state(AcceptedStatus.CONDITIONAL),),
            catch_all=DENVER_CATCH_ALL,
        )
    )

    assert answer.status is AnswerStatus.REJECTED
    assert answer.deciding_layer is Layer.LOCAL
    local, state = answer.layers
    assert local.catch_all is True
    assert local.status is AcceptedStatus.REJECTED
    assert local.quote == DENVER_CATCH_ALL.quote
    assert local.source is not None
    assert local.source.url == DENVER_PAGE.url
    assert state.status is AcceptedStatus.CONDITIONAL


def _assert_conflicted(answer: LayeredAnswer) -> None:
    assert answer.status is AnswerStatus.CONFLICTED
    assert answer.deciding_layer is None
    assert answer.action is None


def test_denver_accepts_state_not_collected_item_is_conflicted() -> None:
    answer = _answer(
        _select(
            (_local(AcceptedStatus.ACCEPTED),),
            (_state(AcceptedStatus.REJECTED, Disposition.UNKNOWN),),
        )
    )

    _assert_conflicted(answer)
    assert [(s.layer, s.status) for s in answer.layers] == [
        (Layer.LOCAL, AcceptedStatus.ACCEPTED),
        (Layer.STATE, AcceptedStatus.REJECTED),
    ]


def test_denver_rejects_state_list_item_before_phase_in_decides() -> None:
    answer = _answer(
        _select(
            (_local(AcceptedStatus.REJECTED, Disposition.LANDFILL),),
            (_state(AcceptedStatus.ACCEPTED),),
        )
    )

    assert answer.status is AnswerStatus.REJECTED
    assert answer.deciding_layer is Layer.LOCAL
    assert [s.layer for s in answer.layers] == [Layer.LOCAL, Layer.STATE]
    assert answer.notes == (
        Note(NoteCode.STATE_REQUIRES_COLLECTION, by=STATE_LIST_REQUIRED_FROM),
    )


def test_denver_rejects_state_list_item_from_phase_in_is_conflicted() -> None:
    answer = _answer(
        _select(
            (_local(AcceptedStatus.REJECTED, Disposition.LANDFILL),),
            (_state(AcceptedStatus.ACCEPTED),),
            today=FROM_2030,
        )
    )

    _assert_conflicted(answer)
    assert [(s.layer, s.status) for s in answer.layers] == [
        (Layer.LOCAL, AcceptedStatus.REJECTED),
        (Layer.STATE, AcceptedStatus.ACCEPTED),
    ]


def test_denver_conditional_on_state_not_collected_item_is_conflicted() -> None:
    answer = _answer(
        _select(
            (_local(AcceptedStatus.CONDITIONAL),),
            (_state(AcceptedStatus.REJECTED, Disposition.UNKNOWN),),
        )
    )

    _assert_conflicted(answer)
    assert [(s.layer, s.status) for s in answer.layers] == [
        (Layer.LOCAL, AcceptedStatus.CONDITIONAL),
        (Layer.STATE, AcceptedStatus.REJECTED),
    ]


def test_denver_rejects_city_option_item_decides() -> None:
    answer = _answer(
        _select(
            (_local(AcceptedStatus.REJECTED, Disposition.LANDFILL),),
            (_state(AcceptedStatus.CONDITIONAL),),
        )
    )

    assert answer.status is AnswerStatus.REJECTED
    assert answer.deciding_layer is Layer.LOCAL
    assert answer.action == Action(disposition="trash")
    assert answer.notes == ()


def test_unknown_status_rule_is_not_stated() -> None:
    answer = _answer(
        _select(
            (_local(AcceptedStatus.UNKNOWN, Disposition.UNKNOWN),),
            (_state(AcceptedStatus.ACCEPTED),),
            today=FROM_2030,
        )
    )

    assert answer.status is AnswerStatus.ACCEPTED
    assert answer.deciding_layer is Layer.STATE
    assert [s.layer for s in answer.layers] == [Layer.STATE]


@pytest.mark.parametrize(
    "state_status", [AcceptedStatus.REJECTED, AcceptedStatus.CONDITIONAL]
)
def test_unknown_status_local_rule_is_never_read_as_not_listed(
    state_status: AcceptedStatus,
) -> None:
    answer = _answer(
        _select(
            (_local(AcceptedStatus.UNKNOWN, Disposition.UNKNOWN),),
            (_state(state_status),),
            catch_all=DENVER_CATCH_ALL,
        )
    )

    assert answer.status is AnswerStatus.NOT_CONFIRMED
    assert answer.deciding_layer is None
    assert [(s.layer, s.status) for s in answer.layers] == [
        (Layer.STATE, state_status)
    ]
    assert Note(NoteCode.CITY_HELP, url=HELP) in answer.notes


def test_only_unknown_status_rules_is_refused_as_status_not_stated() -> None:
    result = _select(
        (_local(AcceptedStatus.UNKNOWN, Disposition.UNKNOWN),),
        (_state(AcceptedStatus.UNKNOWN, Disposition.UNKNOWN),),
    )

    assert result == NoEvaluation(reason=NoEvaluationReason.STATUS_NOT_STATED)


def test_no_rule_on_any_layer_is_no_evidence() -> None:
    result = _select((), (), catch_all=DENVER_CATCH_ALL)

    assert result == NoEvaluation(reason=NoEvaluationReason.NO_EVIDENCE)


def test_city_option_item_with_no_catch_all_states_local_without_quote() -> (
    None
):
    answer = _answer(
        _select((), (_state(AcceptedStatus.CONDITIONAL),), catch_all=None)
    )

    assert answer.status is AnswerStatus.REJECTED
    assert answer.deciding_layer is Layer.LOCAL
    local = answer.layers[0]
    assert local.layer is Layer.LOCAL
    assert (local.quote, local.source, local.date) == (None, None, None)


def test_effective_date_labels_layer_effective() -> None:
    answer = _answer(
        _select(
            (_local(AcceptedStatus.ACCEPTED, effective_from=date(2026, 7, 1)),),
            (_state(AcceptedStatus.ACCEPTED),),
        )
    )

    local, state = answer.layers
    assert (local.date_label, local.date) == (
        DateLabel.EFFECTIVE,
        date(2026, 7, 1),
    )
    assert (state.date_label, state.date) == (
        DateLabel.EFFECTIVE,
        date(2026, 1, 1),
    )


def test_no_effective_date_labels_layer_verified_on() -> None:
    answer = _answer(_select((_local(AcceptedStatus.ACCEPTED),), ()))

    local = answer.layers[0]
    assert (local.date_label, local.date) == (
        DateLabel.VERIFIED_ON,
        date(2026, 11, 2),
    )


def test_recyclable_item_states_disposition_and_steps() -> None:
    answer = _answer(
        _select(
            (
                _local(
                    AcceptedStatus.ACCEPTED,
                    preparation_steps=("Empty and rinse",),
                ),
            ),
            (),
        )
    )

    assert answer.action == Action(
        disposition="recycling", preparation_steps=("Empty and rinse",)
    )
    assert answer.layers[0].action == answer.action


def test_rejected_item_states_where_it_goes() -> None:
    answer = _answer(
        _select(
            (_local(AcceptedStatus.REJECTED, Disposition.HAZARDOUS_WASTE),),
            (),
        )
    )

    assert answer.status is AnswerStatus.REJECTED
    assert answer.action == Action(disposition="hazardous waste")


def test_unknown_disposition_states_no_action() -> None:
    answer = _answer(
        _select((_local(AcceptedStatus.REJECTED, Disposition.UNKNOWN),), ())
    )

    assert answer.status is AnswerStatus.REJECTED
    assert answer.action is None


def test_state_list_decides_from_phase_in() -> None:
    answer = _answer(
        _select(
            (),
            (_state(AcceptedStatus.ACCEPTED),),
            catch_all=DENVER_CATCH_ALL,
            today=FROM_2030,
        )
    )

    assert answer.status is AnswerStatus.ACCEPTED
    assert answer.deciding_layer is Layer.STATE
    assert answer.action == Action(disposition="recycling")
    assert answer.notes == ()


def test_city_without_local_layer_state_list_item_makes_no_cart_claim() -> None:
    answer = _select_without_local_layer(_state(AcceptedStatus.ACCEPTED))

    assert answer.place == BOULDER
    assert answer.status is AnswerStatus.NOT_CONFIRMED
    assert answer.deciding_layer is None
    assert answer.action is None
    assert [s.layer for s in answer.layers] == [Layer.STATE]
    assert set(answer.notes) == {
        Note(NoteCode.NOT_CONFIRMED),
        Note(NoteCode.STATE_REQUIRES_COLLECTION, by=STATE_LIST_REQUIRED_FROM),
        Note(NoteCode.PROGRAM_MAY_DIFFER),
    }


@pytest.mark.parametrize("today", [FROM_2030, date(2031, 6, 1)])
def test_city_without_local_layer_state_list_item_from_phase_in_state_decides(
    today: date,
) -> None:
    answer = _select_without_local_layer(
        _state(AcceptedStatus.ACCEPTED), today=today
    )

    assert answer.status is AnswerStatus.ACCEPTED
    assert answer.deciding_layer is Layer.STATE
    assert answer.action == Action(disposition="recycling")
    assert answer.notes == (Note(NoteCode.PROGRAM_MAY_DIFFER),)


@pytest.mark.parametrize("today", [BEFORE_2030, FROM_2030])
def test_city_without_local_layer_city_option_item_is_left_to_city(
    today: date,
) -> None:
    answer = _select_without_local_layer(
        _state(AcceptedStatus.CONDITIONAL), today=today
    )

    assert answer.status is AnswerStatus.NOT_CONFIRMED
    assert answer.deciding_layer is None
    assert answer.action is None
    assert [s.layer for s in answer.layers] == [Layer.STATE]
    assert set(answer.notes) == {
        Note(NoteCode.NOT_CONFIRMED),
        Note(NoteCode.LEFT_TO_CITY),
        Note(NoteCode.PROGRAM_MAY_DIFFER),
    }


@pytest.mark.parametrize("today", [BEFORE_2030, FROM_2030])
def test_city_without_local_layer_not_collected_item_state_decides_rejected(
    today: date,
) -> None:
    answer = _select_without_local_layer(
        _state(AcceptedStatus.REJECTED, Disposition.UNKNOWN), today=today
    )

    assert answer.status is AnswerStatus.REJECTED
    assert answer.deciding_layer is Layer.STATE
    assert answer.action is None
    assert answer.notes == (Note(NoteCode.PROGRAM_MAY_DIFFER),)
