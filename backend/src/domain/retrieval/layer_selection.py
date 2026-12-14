"""Layer selection: which layer decides, and what each layer states
(plan Reference data, "Layer selection"; D41, D49, D50, D59, D64, D67,
D69).

The state list is read from a state rule's status: `accepted` is the
Minimum Recyclables List, `conditional` the Additional Materials List
left to each city, `rejected` Not Collected.
"""

from collections.abc import Mapping, Sequence
from datetime import date

from src.domain.knowledge_base.catch_all import CatchAllLine
from src.domain.knowledge_base.rule import AcceptedStatus
from src.domain.knowledge_base.source import SourceDocument, SourceId
from src.domain.retrieval.disagreement import LayerResolution, resolve_layer
from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layered_answer import (
    AnswerStatus,
    DateLabel,
    Layer,
    LayeredAnswer,
    LayerRules,
    LayerStatement,
    MatchedRule,
    MaterialRef,
    Note,
    NoteCode,
    PlaceRef,
    SourceRef,
    action_of,
)

# Before this day the Minimum Recyclables List never decides a city's
# cart (D49). TODO: verify -- the spec says "by 2030"; no source read
# gives the exact day.
STATE_LIST_REQUIRED_FROM = date(2030, 1, 1)

_SAFER_STEP = "safer_step"
_ACCEPTING = (AcceptedStatus.ACCEPTED, AcceptedStatus.CONDITIONAL)


def select_layers(
    local_rules: LayerRules,
    state_rules: LayerRules,
    catch_all: CatchAllLine | None,
    place_has_rules: bool,
    help_url: str | None,
    sources: Mapping[SourceId, SourceDocument],
    today: date,
) -> LayeredAnswer | NoEvaluation:
    """`local_rules` and `state_rules` hold the current unqualified rules
    on each layer's matched materials; `catch_all` is the place's own
    catch-all line, its source among `sources`. `help_url` is None only
    for a place with no stored place, so no local layer."""
    if not local_rules.rules and not state_rules.rules:
        return NoEvaluation(reason=NoEvaluationReason.NO_EVIDENCE)
    local = _stated(local_rules.rules)
    state = _stated(state_rules.rules)
    if not local and not state:
        return NoEvaluation(reason=NoEvaluationReason.STATUS_NOT_STATED)

    local_statements = tuple(
        _rule_statement(Layer.LOCAL, local_rules.place, m, sources)
        for m in local
    )
    state_statements = tuple(
        _rule_statement(Layer.STATE, state_rules.place, m, sources)
        for m in state
    )
    local_res = _resolve(local)
    state_res = _resolve(state)
    notes = _disagreement_notes(Layer.LOCAL, local_res) + _disagreement_notes(
        Layer.STATE, state_res
    )
    before_phase_in = today < STATE_LIST_REQUIRED_FROM
    place = local_rules.place

    if local_res is not None:
        both = local_statements + state_statements
        if state_res is None:
            return _decided(place, Layer.LOCAL, local_res, both, notes)
        local_status, state_status = local_res.status, state_res.status
        list_item_rejected = (
            local_status is AcceptedStatus.REJECTED
            and state_status is AcceptedStatus.ACCEPTED
        )
        if (
            local_status in _ACCEPTING
            and state_status is AcceptedStatus.REJECTED
        ) or (list_item_rejected and not before_phase_in):
            return LayeredAnswer(
                place=place,
                status=AnswerStatus.CONFLICTED,
                deciding_layer=None,
                layers=both,
                action=None,
                notes=notes,
            )
        if list_item_rejected:
            notes += (_state_requires_collection(),)
        return _decided(place, Layer.LOCAL, local_res, both, notes)

    assert state_res is not None
    if help_url is None:
        return _without_local_layer(
            place, state_res, state_statements, notes, before_phase_in
        )
    state_status = state_res.status
    if state_status is AcceptedStatus.ACCEPTED and not before_phase_in:
        return _decided(place, Layer.STATE, state_res, state_statements, notes)
    # A place rule of status `unknown` lists the item without a status:
    # never not collected, and its catch-all line does not speak for it.
    place_lists_item = bool(local_rules.rules)
    if (
        place_has_rules
        and not place_lists_item
        and state_status is not AcceptedStatus.ACCEPTED
    ):
        # The place lists items of its own and not this one: not collected
        # (AC-74), stated by its catch-all line when one is stored.
        not_collected = _place_statement(
            place, catch_all, AcceptedStatus.REJECTED, sources
        )
        return LayeredAnswer(
            place=place,
            status=AnswerStatus.REJECTED,
            deciding_layer=Layer.LOCAL,
            layers=(not_collected, *state_statements),
            action=None,
            notes=notes,
        )
    # Not confirmed: no layer decides; the state layer and the place's
    # catch-all line travel with a pointer to the place's own help.
    beside = (
        ()
        if catch_all is None or place_lists_item
        else (_place_statement(place, catch_all, None, sources),)
    )
    notes += (Note(NoteCode.NOT_CONFIRMED),)
    if state_status is AcceptedStatus.ACCEPTED:
        notes += (_state_requires_collection(),)
    notes += (Note(NoteCode.CITY_HELP, url=help_url),)
    return LayeredAnswer(
        place=place,
        status=AnswerStatus.NOT_CONFIRMED,
        deciding_layer=None,
        layers=(*beside, *state_statements),
        action=None,
        notes=notes,
    )


def _without_local_layer(
    place: PlaceRef,
    state: LayerResolution,
    statements: tuple[LayerStatement, ...],
    notes: tuple[Note, ...],
    before_phase_in: bool,
) -> LayeredAnswer:
    """The state layer alone, which never speaks for the city's cart on a
    list item before the phase-in or on an item left to each city (D12,
    D51, D53)."""
    notes += (Note(NoteCode.PROGRAM_MAY_DIFFER),)
    if state.status is AcceptedStatus.REJECTED or (
        state.status is AcceptedStatus.ACCEPTED and not before_phase_in
    ):
        return _decided(place, Layer.STATE, state, statements, notes)
    claim = (
        _state_requires_collection()
        if state.status is AcceptedStatus.ACCEPTED
        else Note(NoteCode.LEFT_TO_CITY)
    )
    return LayeredAnswer(
        place=place,
        status=AnswerStatus.NOT_CONFIRMED,
        deciding_layer=None,
        layers=statements,
        action=None,
        notes=(Note(NoteCode.NOT_CONFIRMED), claim, *notes),
    )


def _stated(rules: Sequence[MatchedRule]) -> tuple[MatchedRule, ...]:
    """A rule of status `unknown` states no status: read as absent."""
    return tuple(
        m for m in rules if m.rule.accepted_status is not AcceptedStatus.UNKNOWN
    )


def _resolve(rules: Sequence[MatchedRule]) -> LayerResolution | None:
    return resolve_layer([m.rule for m in rules]) if rules else None


def _disagreement_notes(
    layer: Layer, resolution: LayerResolution | None
) -> tuple[Note, ...]:
    if resolution is None:
        return ()
    notes: tuple[Note, ...] = ()
    if resolution.tiebreak_followed:
        notes += (
            Note(NoteCode.TIEBREAK_FOLLOWED, rule=_SAFER_STEP, layer=layer),
        )
    if resolution.options:
        notes += (Note(NoteCode.OPTIONS, layer=layer),)
    return notes


def _state_requires_collection() -> Note:
    return Note(NoteCode.STATE_REQUIRES_COLLECTION, by=STATE_LIST_REQUIRED_FROM)


def _decided(
    place: PlaceRef,
    layer: Layer,
    resolution: LayerResolution,
    statements: tuple[LayerStatement, ...],
    notes: tuple[Note, ...],
) -> LayeredAnswer:
    return LayeredAnswer(
        place=place,
        status=AnswerStatus(resolution.status.value),
        deciding_layer=layer,
        layers=statements,
        action=resolution.action,
        notes=notes,
    )


def _dated(
    effective_from: date | None, source: SourceDocument | None
) -> tuple[DateLabel | None, date | None]:
    """`effective` with the rule's, else the source's, effective date;
    otherwise `verified_on` the day the source was fetched (D17)."""
    if effective_from is not None:
        return DateLabel.EFFECTIVE, effective_from
    if source is None:
        return None, None
    if source.effective_date is not None:
        return DateLabel.EFFECTIVE, source.effective_date
    return DateLabel.VERIFIED_ON, source.fetched_at.date()


def _source_ref(source: SourceDocument | None) -> SourceRef | None:
    return None if source is None else SourceRef(source.title, source.url)


def _rule_statement(
    layer: Layer,
    place: PlaceRef,
    matched: MatchedRule,
    sources: Mapping[SourceId, SourceDocument],
) -> LayerStatement:
    rule = matched.rule
    source = sources.get(rule.source_document_id)
    label, dated = _dated(rule.effective_from, source)
    return LayerStatement(
        layer=layer,
        place=place,
        material=MaterialRef(
            matched.material.canonical_name, matched.material.slug
        ),
        status=rule.accepted_status,
        quote=rule.source_quote,
        source=_source_ref(source),
        date_label=label,
        date=dated,
        catch_all=False,
        action=action_of(rule),
    )


def _place_statement(
    place: PlaceRef,
    catch_all: CatchAllLine | None,
    status: AcceptedStatus | None,
    sources: Mapping[SourceId, SourceDocument],
) -> LayerStatement:
    """The place's own layer stated by its catch-all line (TR-12); with no
    line stored it has no quote, source or date to give."""
    source = (
        None if catch_all is None else sources.get(catch_all.source_document_id)
    )
    label, dated = _dated(None, source)
    return LayerStatement(
        layer=Layer.LOCAL,
        place=place,
        material=None,
        status=status,
        quote=None if catch_all is None else catch_all.quote,
        source=_source_ref(source),
        date_label=label,
        date=dated,
        catch_all=catch_all is not None,
        action=None,
    )
