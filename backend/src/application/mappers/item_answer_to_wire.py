"""Map an item lookup -- an answer, candidates, a miss or a refusal, with
its reading -- to the `check_item` wire models."""

from src.api.schemas.item_answer import (
    ActionWire,
    AnswerBodyWire,
    AnswerWire,
    BasisNote,
    CityHelpNote,
    HaulerMayDifferNote,
    LayerReadingWire,
    LayerWire,
    LeftToCityNote,
    LookupCandidatesWire,
    LookupCandidateWire,
    MaterialWire,
    NotConfirmedNote,
    NoteWire,
    NotFoundWire,
    OptionsNote,
    PlaceCandidatesWire,
    PlaceWire,
    ProgramMayDifferNote,
    ReadingWire,
    RefusalBodyWire,
    RefusalWire,
    SourceWire,
    StateRequiresCollectionNote,
    StatusWord,
    StepSourceWire,
    TiebreakFollowedNote,
    UnverifiedWordNote,
)
from src.domain.knowledge_base.rule import AcceptedStatus
from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layered_answer import (
    Action,
    Candidates,
    ItemLookup,
    LayeredAnswer,
    LayerStatement,
    MaterialRef,
    Note,
    NoteCode,
    PlaceCandidates,
    PlaceRef,
    Reading,
    SourceRef,
)


def item_answer_to_wire(
    result: ItemLookup,
) -> (
    AnswerWire
    | LookupCandidatesWire
    | PlaceCandidatesWire
    | NotFoundWire
    | RefusalWire
):
    reading = _reading(result.reading)
    outcome = result.outcome
    if isinstance(outcome, PlaceCandidates):
        return PlaceCandidatesWire(
            reading=reading, places=[_place(p) for p in outcome.places]
        )
    if isinstance(outcome, Candidates):
        return LookupCandidatesWire(
            place=_place(outcome.place),
            reading=reading,
            candidates=[
                LookupCandidateWire(
                    material=_material(c.material),
                    qualifier=c.qualifier,
                    answer=_body(c.outcome),
                )
                for c in outcome.candidates
            ],
        )
    if isinstance(outcome, NoEvaluation):
        if outcome.reason is NoEvaluationReason.UNCERTAIN_MATERIAL:
            return NotFoundWire(reading=reading, closest=list(outcome.closest))
        return RefusalWire(reason=outcome.reason, reading=reading)
    body = _answer(outcome)
    return AnswerWire(
        place=body.place,
        status=body.status,
        deciding_layer=body.deciding_layer,
        layers=body.layers,
        action=body.action,
        notes=body.notes,
        reading=reading,
    )


def layers_to_wire(answer: LayeredAnswer) -> list[LayerWire]:
    return [_layer(s) for s in answer.layers]


def _body(
    outcome: LayeredAnswer | NoEvaluation,
) -> AnswerBodyWire | RefusalBodyWire:
    if isinstance(outcome, NoEvaluation):
        return RefusalBodyWire(reason=outcome.reason)
    return _answer(outcome)


def _answer(answer: LayeredAnswer) -> AnswerBodyWire:
    return AnswerBodyWire(
        place=_place(answer.place),
        status=answer.status,
        deciding_layer=answer.deciding_layer,
        layers=layers_to_wire(answer),
        action=_action(answer.action),
        notes=[_note(n) for n in answer.notes],
    )


def _reading(reading: Reading) -> ReadingWire:
    return ReadingWire(
        item=reading.item,
        layers=[
            LayerReadingWire(
                layer=r.layer, material=_material(r.material), alias=r.alias
            )
            for r in reading.layers
        ],
        qualifiers=list(reading.qualifiers),
        unrecognized=list(reading.unrecognized),
    )


def _place(place: PlaceRef) -> PlaceWire:
    return PlaceWire(name=place.name, slug=place.slug)


def _material(material: MaterialRef) -> MaterialWire:
    return MaterialWire(name=material.name, slug=material.slug)


def _action(action: Action | None) -> ActionWire | None:
    if action is None:
        return None
    return ActionWire(
        disposition=action.disposition,
        preparation_steps=list(action.preparation_steps),
        step_sources=[
            StepSourceWire(step=s.step, source=_source(s.source))
            for s in action.step_sources
        ],
    )


def _source(source: SourceRef | None) -> SourceWire:
    """Raises ValueError on a source `check_complete` would refuse."""
    if source is None:
        raise ValueError("a step with no source never leaves")
    return SourceWire(title=source.title, url=source.url)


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
            else _material(statement.material)
        ),
        status=_status(statement.status),
        quote=statement.quote,
        source=_source(statement.source),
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
        case NoteCode.UNVERIFIED_WORD:
            if note.word is None:
                raise ValueError("the note names its word")
            return UnverifiedWordNote(word=note.word)
        case NoteCode.BASIS:
            if note.material is None:
                raise ValueError("the note names the basis material")
            return BasisNote(material=_material(note.material))
        case NoteCode.PROGRAM_MAY_DIFFER:
            return ProgramMayDifferNote()
        case NoteCode.LEFT_TO_CITY:
            return LeftToCityNote()
        case NoteCode.HAULER_MAY_DIFFER:
            return HaulerMayDifferNote()
