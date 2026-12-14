"""Map a layered answer or a refusal to the `check_item` wire models."""

from src.api.schemas.item_answer import (
    ActionWire,
    AnswerWire,
    CityHelpNote,
    LayerWire,
    MaterialWire,
    NotConfirmedNote,
    NoteWire,
    OptionsNote,
    PlaceWire,
    RefusalWire,
    SourceWire,
    StateRequiresCollectionNote,
    StatusWord,
    TiebreakFollowedNote,
)
from src.domain.knowledge_base.rule import AcceptedStatus
from src.domain.retrieval.evaluated_answer import NoEvaluation
from src.domain.retrieval.layered_answer import (
    Action,
    LayeredAnswer,
    LayerStatement,
    Note,
    NoteCode,
    PlaceRef,
)


def item_answer_to_wire(
    result: LayeredAnswer | NoEvaluation,
) -> AnswerWire | RefusalWire:
    if isinstance(result, NoEvaluation):
        return RefusalWire(reason=result.reason)
    return AnswerWire(
        place=_place(result.place),
        status=result.status,
        deciding_layer=result.deciding_layer,
        layers=[_layer(s) for s in result.layers],
        action=_action(result.action),
        notes=[_note(n) for n in result.notes],
    )


def _place(place: PlaceRef) -> PlaceWire:
    return PlaceWire(name=place.name, slug=place.slug)


def _action(action: Action | None) -> ActionWire | None:
    if action is None:
        return None
    return ActionWire(
        disposition=action.disposition,
        preparation_steps=list(action.preparation_steps),
    )


def _status(status: AcceptedStatus | None) -> StatusWord | None:
    match status:
        case None:
            return None
        case AcceptedStatus.ACCEPTED:
            return "accepted"
        case AcceptedStatus.REJECTED:
            return "rejected"
        case AcceptedStatus.CONDITIONAL:
            return "conditional"
        case AcceptedStatus.UNKNOWN:
            raise ValueError("a rule of unknown status is never stated")


def _layer(statement: LayerStatement) -> LayerWire:
    """Raises ValueError on a statement `check_complete` would refuse."""
    if (
        statement.quote is None
        or statement.source is None
        or statement.date_label is None
        or statement.date is None
    ):
        raise ValueError("an ungrounded layer statement never leaves")
    return LayerWire(
        layer=statement.layer,
        place=_place(statement.place),
        material=(
            None
            if statement.material is None
            else MaterialWire(
                name=statement.material.name, slug=statement.material.slug
            )
        ),
        status=_status(statement.status),
        quote=statement.quote,
        source=SourceWire(
            title=statement.source.title, url=statement.source.url
        ),
        date_label=statement.date_label,
        date=statement.date,
        catch_all=statement.catch_all,
        action=_action(statement.action),
    )


def _note(note: Note) -> NoteWire:
    match note.code:
        case NoteCode.NOT_CONFIRMED:
            return NotConfirmedNote()
        case NoteCode.STATE_REQUIRES_COLLECTION:
            if note.by is None:
                raise ValueError("the note names the year collection starts")
            return StateRequiresCollectionNote(by=note.by)
        case NoteCode.CITY_HELP:
            if note.url is None:
                raise ValueError("the note carries the place's help link")
            return CityHelpNote(url=note.url)
        case NoteCode.TIEBREAK_FOLLOWED:
            if note.layer is None:
                raise ValueError("the note names its layer")
            return TiebreakFollowedNote(layer=note.layer)
        case NoteCode.OPTIONS:
            if note.layer is None:
                raise ValueError("the note names its layer")
            return OptionsNote(layer=note.layer)
