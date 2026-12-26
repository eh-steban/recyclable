"""LookUpItem: what to do with an item in a place, from its stored layers.

Read-only: the lookup calls repo finders alone and no model (TR-14,
INV-AUTH-001, INV-OPS-001). The item, in the user's own words, is matched
on each layer separately (D56); its other words are read as qualifiers
or noted as unrecognized (D28, D71, D72).
"""

import dataclasses
import logging
import time
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from src.application.answer_cache import AnswerCache, CacheTag
from src.domain.knowledge_base.catch_all import CatchAllLine
from src.domain.knowledge_base.catch_all_repo import CatchAllRepo
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionType,
)
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo
from src.domain.knowledge_base.material import Material
from src.domain.knowledge_base.material_normalizer import (
    AMBIGUOUS_CAP,
    MaterialNormalizer,
)
from src.domain.knowledge_base.normalization_result import (
    Ambiguous,
    NormalizationResult,
    Resolved,
    Uncertain,
)
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition, Rule
from src.domain.knowledge_base.rule_repo import RuleRepo
from src.domain.knowledge_base.source import SourceDocument, SourceId
from src.domain.knowledge_base.source_repo import SourceRepo
from src.domain.knowledge_base.taxonomy import same_substance, substance_of
from src.domain.knowledge_base.words import words_of
from src.domain.retrieval.completeness import check_complete
from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layer_selection import (
    STATE_LIST_REQUIRED_FROM,
    select_layers,
)
from src.domain.retrieval.layered_answer import (
    Candidate,
    Candidates,
    ItemLookup,
    Layer,
    LayeredAnswer,
    LayerReading,
    LayerRules,
    MatchedRule,
    MaterialRef,
    Note,
    NoteCode,
    PlaceCandidates,
    PlaceRef,
    Reading,
)
from src.domain.retrieval.location_resolver import (
    COLORADO_SLUG,
    PlaceDirectory,
    resolve_location,
)
from src.domain.retrieval.qualifiers import (
    QUALIFIER_STOPWORDS,
    WordReading,
    agrees_with,
    analogy_words,
    checked_words,
    is_line_on,
    lines_of_class,
    negated_words,
    pick_rules,
    picks_line,
    read_words,
    refused_in_any_state,
    says_state,
    taken_once_clean,
)
from src.domain.retrieval.unserved_request import (
    UnservedRequest,
    UnservedRequestLog,
    recorded_location,
    unserved_reason,
)
from src.domain.retrieval.us_places import UsPlaces

logger = logging.getLogger(__name__)

# The most materials a miss names as closest (AC-31).
_CLOSEST_CAP = 5

# A layer's deciding rules, or one line per qualifier (TR-16).
type _Pick = tuple[Rule, ...] | Mapping[str, tuple[Rule, ...]]

# A candidate's rules on each layer it is read on.
type _ByLayer = dict[Layer, list[Rule]]


@dataclass(frozen=True, slots=True)
class _LayerMatch:
    layer: Layer
    place: Jurisdiction
    match: NormalizationResult


def match_on_layer(
    text: str,
    layer: Layer,
    place: Jurisdiction,
    normalizer: MaterialNormalizer,
) -> _LayerMatch:
    """The item matched on one place's layer alone, against the materials
    holding a current rule there (D56, INV-AUTH-002)."""
    return _LayerMatch(layer, place, normalizer.normalize(text, place.id))


@dataclass(frozen=True, slots=True)
class LayerReads:
    """The stored reads that turn each layer's deciding rules into an
    answer, shared by the lookup and the pages (INV-PROD-003)."""

    rules: RuleRepo
    sources: SourceRepo
    catch_alls: CatchAllRepo

    def assemble(
        self,
        place: PlaceRef,
        local: Jurisdiction | None,
        state: Jurisdiction | None,
        local_rules: tuple[MatchedRule, ...],
        state_rules: tuple[MatchedRule, ...],
        today: date,
    ) -> LayeredAnswer | NoEvaluation:
        """The layered answer from each layer's deciding rules."""
        own_sources = (
            []
            if local is None
            else self.sources.find_for_jurisdiction(local.id)
        )
        catch_all = self._catch_all(own_sources)
        sources = self._sources_of(local_rules + state_rules, own_sources)
        answer = select_layers(
            LayerRules(place=place, rules=local_rules),
            # With no state layer stored, the state place is never stated.
            LayerRules(
                place=place if state is None else _ref(state),
                rules=state_rules,
            ),
            catch_all,
            local is not None
            and bool(self.rules.find_for_jurisdiction(local.id)),
            None if local is None else local.help_url,
            sources,
            today,
        )
        if isinstance(answer, NoEvaluation):
            return answer
        covering = {
            layer
            for layer, matched in (
                (Layer.LOCAL, local_rules),
                (Layer.STATE, state_rules),
            )
            if any(
                m.rule.accepted_status is not AcceptedStatus.UNKNOWN
                for m in matched
            )
        }
        return check_complete(answer, covering)

    def _catch_all(
        self, own_sources: list[SourceDocument]
    ) -> CatchAllLine | None:
        """The place's catch-all line, from its most authoritative source
        that holds one."""
        ranked = sorted(
            own_sources, key=lambda s: (s.authority_level, s.fetched_at)
        )
        for source in ranked:
            line = self.catch_alls.find_for_source(source.id)
            if line is not None:
                return line
        return None

    def _sources_of(
        self,
        matched: tuple[MatchedRule, ...],
        own_sources: list[SourceDocument],
    ) -> dict[SourceId, SourceDocument]:
        sources = {s.id: s for s in own_sources}
        cited = {m.rule.source_document_id for m in matched} | {
            s.source_document_id for m in matched for s in m.rule.step_sources
        }
        for source_id in cited:
            if source_id not in sources:
                found = self.sources.find_by_id(source_id)
                if found is not None:
                    sources[source_id] = found
        return sources


def _printable(text: str) -> str:
    """Control and unpaired surrogate characters as spaces: a NUL or a
    surrogate cannot be stored in Postgres."""
    return "".join(
        " " if unicodedata.category(c) in ("Cc", "Cs") else c for c in text
    )


class LookUpItem:
    def __init__(  # one finder port per stored aggregate the answer reads
        self,
        *,
        jurisdiction_repo: JurisdictionRepo,
        rule_repo: RuleRepo,
        source_repo: SourceRepo,
        catch_all_repo: CatchAllRepo,
        place_directory: PlaceDirectory,
        material_normalizer: MaterialNormalizer,
        today: Callable[[], date],
        answer_cache: AnswerCache,
        unserved_log: UnservedRequestLog,
        now: Callable[[], datetime],
        us_places: UsPlaces,
    ) -> None:
        self._us_places: UsPlaces = us_places
        self._places: JurisdictionRepo = jurisdiction_repo
        self._directory: PlaceDirectory = place_directory
        self._rules: RuleRepo = rule_repo
        self._normalizer: MaterialNormalizer = material_normalizer
        self._today: Callable[[], date] = today
        self._cache: AnswerCache = answer_cache
        self._unserved: UnservedRequestLog = unserved_log
        self._now: Callable[[], datetime] = now
        self._layers: LayerReads = LayerReads(
            rules=rule_repo, sources=source_repo, catch_alls=catch_all_repo
        )

    def execute(
        self, item: str, location: str, provider: str | None = None
    ) -> ItemLookup:
        """No provider rules are stored (D61), so a provider changes no
        answer; every answer notes a hauler may differ (AC-37, AC-58).

        A repeat request is answered from the cache while nothing the answer
        reads has changed (TR-20). A request it does not serve is recorded,
        cache hits included (D66)."""
        started = time.perf_counter()
        item, location = _printable(item), _printable(location)
        # Read before the store, so an answer built from a later store is
        # tagged older and dropped by the next lookup.
        tag = CacheTag(
            fingerprint=self._rules.current_fingerprint(),
            from_phase_in=self._today() >= STATE_LIST_REQUIRED_FROM,
        )
        result = self._cache.get(item, location, tag)
        cached = result is not None
        if result is None:
            result = self._look_up(item, location)
            self._cache.put(item, location, tag, result)
        unserved = unserved_reason(result.outcome)
        if unserved is not None:
            self._unserved.record(
                UnservedRequest(
                    item=item,
                    location=recorded_location(
                        location, self._known_place(location)
                    ),
                    reason=unserved,
                    requested_at=self._now(),
                )
            )
        logger.info(
            "look_up_item: outcome=%s unserved=%s item_len=%d has_provider=%s"
            + " unrecognized=%d cached=%s duration_ms=%.1f",
            _kind(result.outcome),
            unserved,
            len(item),
            provider is not None,
            len(result.reading.unrecognized),
            cached,
            (time.perf_counter() - started) * 1000,
        )
        return result

    def _known_place(self, location: str) -> str | None:
        """The city and state a location names, a ZIP's city included."""
        places = resolve_location(location, self._directory)
        if len(places) == 1:
            return f"{places[0].name}, CO"
        return self._us_places.find(location)

    def _look_up(self, item: str, location: str) -> ItemLookup:
        places = resolve_location(location, self._directory)
        if len(places) > 1:
            return ItemLookup(Reading(item), PlaceCandidates(places))
        if not places:
            return ItemLookup(
                Reading(item),
                NoEvaluation(reason=NoEvaluationReason.OUT_OF_JURISDICTION),
            )
        layers = self._places.find_layers(places[0].slug)
        if layers:
            local: Jurisdiction | None = layers[0]
            place = _ref(layers[0])
            state = next(
                (p for p in layers[1:] if p.type is JurisdictionType.STATE),
                None,
            )
        else:
            # A Colorado place with no stored place has no local layer; the
            # state layer alone answers (AC-32, INV-PROD-002).
            local, place = None, places[0]
            state = self._places.find_by_slug(COLORADO_SLUG)
        matches = [
            match_on_layer(item, layer, on, self._normalizer)
            for layer, on in ((Layer.LOCAL, local), (Layer.STATE, state))
            if on is not None
        ]
        if not matches:
            return ItemLookup(
                Reading(item),
                NoEvaluation(reason=NoEvaluationReason.NO_EVIDENCE),
            )
        if all(isinstance(m.match, Uncertain) for m in matches):
            return _not_found(item, matches)
        matches = self._less_a_silent_city(matches)
        settled = [self._by_its_own_line(item, m) for m in matches]
        if any(isinstance(m.match, Ambiguous) for m in settled):
            # The candidates are kinds, so each keeps its own line.
            settled = [
                m if isinstance(m.match, Ambiguous) else s
                for m, s in zip(matches, settled, strict=True)
            ]
        matches = settled
        return _Reader(self, item, place, local, state, matches).read()

    def _less_a_silent_city(
        self, matches: list[_LayerMatch]
    ) -> list[_LayerMatch]:
        """The matches less the city's, when it knows only several
        materials that are each words of an item the state names, and takes
        each of them at the curb: "cardboard" and "carton" say nothing of a
        cardboard egg carton (D50, D99)."""
        by_layer = {m.layer: m for m in matches}
        city, state = by_layer.get(Layer.LOCAL), by_layer.get(Layer.STATE)
        if (
            city is None
            or state is None
            or not isinstance(city.match, Ambiguous)
            or city.match.named is not None
            or not isinstance(state.match, Resolved)
        ):
            return matches
        rules = [
            rule
            for material in city.match.candidates
            for rule in self.rules_on(city.place, material)
        ]
        said = {word for r in rules for word in words_of(r.source_quote)}
        left = set(city.match.leftover) - QUALIFIER_STOPWORDS - said
        if not left - set(state.match.leftover) or any(
            r.accepted_status is AcceptedStatus.REJECTED
            or r.disposition is not Disposition.CURBSIDE_RECYCLE
            for r in rules
        ):
            return matches
        return [state]

    def _by_its_own_line(self, item: str, matched: _LayerMatch) -> _LayerMatch:
        """A class the place has a plain rule on is read as itself, not
        asked about, when the item says no more than its name and no rule
        on its kinds handles one otherwise (D94), or when a line of its own
        is on the very state the item says and agrees with its kinds'
        rules (D96)."""
        match = matched.match
        kinds: tuple[Material, ...]
        if isinstance(match, Ambiguous) and match.named is not None:
            named, kinds = match.named, match.kinds
        elif isinstance(match, Resolved) and match.only_kind_of is not None:
            named = Resolved(match.only_kind_of, match.alias, match.leftover)
            kinds = (match.material,)
        else:
            return matched
        lines = self.rules_on(matched.place, named.material)
        of_kinds = [
            rule
            for kind in kinds
            for rule in self.rules_on(matched.place, kind)
        ]
        if any(
            is_line_on(rule, item, named.leftover)
            and agrees_with(rule, of_kinds)
            for rule in lines
        ):
            return dataclasses.replace(matched, match=named)
        own = [rule for rule in lines if rule.qualifier is None]
        if not own:
            return matched
        handled = {
            (
                AcceptedStatus.ACCEPTED
                if rule.accepted_status is AcceptedStatus.CONDITIONAL
                else rule.accepted_status,
                rule.disposition,
            )
            for rule in (*own, *of_kinds)
        }
        if len(handled) == 1 and QUALIFIER_STOPWORDS.issuperset(named.leftover):
            return dataclasses.replace(matched, match=named)
        if isinstance(match, Ambiguous):
            return matched
        return dataclasses.replace(
            matched, match=Ambiguous((named.material, *kinds), named.leftover)
        )

    def rules_on(self, place: Jurisdiction, material: Material) -> list[Rule]:
        return self._rules.find_all_for(place.id, material.id)

    def rules_on_class(
        self, place: Jurisdiction, material: Material
    ) -> list[Rule]:
        if material.parent_id is None:
            return []
        return self._rules.find_all_for(place.id, material.parent_id)

    def refusals_of_substance(
        self, item: str, place: Jurisdiction, material: Material
    ) -> list[Rule]:
        """The place's refusals of what the material is made of in a state
        the item says: "Wet or greasy paper", for a wet newspaper."""
        made_of = substance_of(material)
        if made_of is None:
            return []
        match = self._normalizer.normalize(made_of, place.id)
        if (
            not isinstance(match, Resolved)
            or match.material.canonical_name.casefold() != made_of
        ):
            return []
        return [
            rule
            for rule in self.rules_on(place, match.material)
            if rule.accepted_status is AcceptedStatus.REJECTED
            and rule.qualifier is not None
            and says_state(rule.qualifier, item)
        ]

    def known_qualifiers(self) -> frozenset[str]:
        return self._rules.qualifier_words()

    def assemble(
        self,
        place: PlaceRef,
        local: Jurisdiction | None,
        state: Jurisdiction | None,
        local_rules: tuple[MatchedRule, ...],
        state_rules: tuple[MatchedRule, ...],
    ) -> LayeredAnswer | NoEvaluation:
        return self._layers.assemble(
            place, local, state, local_rules, state_rules, self._today()
        )


class _Reader:
    """One lookup's layer matches, read into an answer or candidates."""

    def __init__(
        self,
        use_case: LookUpItem,
        item: str,
        place: PlaceRef,
        local: Jurisdiction | None,
        state: Jurisdiction | None,
        matches: Sequence[_LayerMatch],
    ) -> None:
        self._use_case: LookUpItem = use_case
        self._item: str = item
        self._place: PlaceRef = place
        self._local: Jurisdiction | None = local
        self._state: Jurisdiction | None = state
        self._vague: list[tuple[_LayerMatch, Ambiguous]] = [
            (m, m.match) for m in matches if isinstance(m.match, Ambiguous)
        ]
        self._resolved: dict[Layer, Resolved] = {}
        # Dirty states the city's rules cover (D95); a state candidate need
        # not name them too.
        self._washed: tuple[str, ...] = ()
        self._rules: dict[Layer, list[Rule]] = {}
        for m in matches:
            if isinstance(m.match, Resolved):
                self._resolved[m.layer] = m.match
                self._rules[m.layer] = use_case.rules_on(
                    m.place, m.match.material
                )
        # Each candidate's rules on the layer that gives the candidates and
        # on every layer not resolved to a material, so a candidate's answer
        # is the one its own lookup gives (INV-PROD-002).
        places = {
            layer: on
            for layer, on in ((Layer.LOCAL, local), (Layer.STATE, state))
            if on is not None
        }
        self._candidate_rules: list[tuple[Material, _ByLayer]] = (
            [
                (
                    material,
                    {
                        layer: use_case.rules_on(place, material)
                        for layer, place in places.items()
                        if layer not in self._resolved
                    },
                )
                for material in self._vague[0][1].candidates
            ]
            if self._vague
            else []
        )

    def read(self) -> ItemLookup:
        resolved = list(self._resolved.values())
        vague = [v for _, v in self._vague]
        leftovers = [r.leftover for r in resolved] + [v.leftover for v in vague]
        # A word some layer's match covers is accounted for.
        checked = checked_words(
            (w for w in leftovers[0] if all(w in lo for lo in leftovers)),
            [name for r in resolved for name in _names(r)]
            + [m.canonical_name for v in vague for m in v.candidates],
        )
        words = self._sorted_words(checked)
        if words.uncovered and self._take_refusals_of_substance():
            words = self._sorted_words(checked)
        if words.uncovered and self._take_lines_of_class(words):
            words = self._sorted_words(checked)
        words = self._once_clean(words)
        if words.uncovered and refused_in_any_state(
            self._rules.get(Layer.LOCAL, []), words.uncovered
        ):
            words = WordReading(
                tuple(w for w in words.qualifiers if w not in words.uncovered),
                unrecognized=(*words.unrecognized, *words.uncovered),
            )
        reading = Reading(
            item=self._item,
            layers=tuple(
                LayerReading(
                    layer,
                    _material_ref(r.material),
                    None if r.alias is None else r.alias.alias,
                )
                for layer, r in self._resolved.items()
            ),
            qualifiers=words.qualifiers,
            unrecognized=words.unrecognized,
        )
        if words.uncovered:
            return ItemLookup(
                reading,
                NoEvaluation(reason=NoEvaluationReason.UNCOVERED_QUALIFIER),
            )
        notes = tuple(
            Note(NoteCode.UNVERIFIED_WORD, word=w) for w in words.unrecognized
        ) + tuple(
            dict.fromkeys(
                Note(NoteCode.BASIS, material=_material_ref(r.material))
                for r in resolved
                if r.alias is not None and r.alias.analogy
            )
        )
        picks: dict[Layer, _Pick] = {
            layer: self._named_line(
                pick_rules(
                    self._rules[layer], (*words.qualifiers, *_analogy_of(r))
                ),
                r.material,
            )
            for layer, r in self._resolved.items()
        }
        return ItemLookup(
            reading,
            self._outcome(
                picks,
                notes,
                tuple(w for w in words.qualifiers if w not in self._washed),
            ),
        )

    def _sorted_words(self, checked: tuple[str, ...]) -> WordReading:
        return read_words(
            checked,
            self._use_case.known_qualifiers() if checked else frozenset(),
            [rule for rules in self._rules.values() for rule in rules]
            + [
                rule
                for _, by_layer in self._candidate_rules
                for rules in by_layer.values()
                for rule in rules
            ],
            self._item,
        )

    def _take_refusals_of_substance(self) -> bool:
        """Add the city's refusals of what the item is made of to its own
        rules (D89); whether there were any."""
        own = self._rules.get(Layer.LOCAL, [])
        if (
            self._local is None
            or not own
            or any(
                rule.accepted_status is not AcceptedStatus.ACCEPTED
                or rule.disposition is not Disposition.CURBSIDE_RECYCLE
                for rule in own
            )
        ):
            return False
        more = self._use_case.refusals_of_substance(
            self._item, self._local, self._resolved[Layer.LOCAL].material
        )
        self._rules[Layer.LOCAL] = [*own, *more]
        return bool(more)

    def _take_lines_of_class(self, words: WordReading) -> bool:
        """Add the city's lines on the item's class that are on the state it
        says to its own rules: "#7" for a plastic tub (D96); whether there
        were any."""
        found = self._resolved.get(Layer.LOCAL)
        if self._local is None or found is None:
            return False
        own = self._rules[Layer.LOCAL]
        more = lines_of_class(
            own,
            self._use_case.rules_on_class(self._local, found.material),
            self._item,
            words,
        )
        self._rules[Layer.LOCAL] = [*own, *more]
        return bool(more)

    def _once_clean(self, words: WordReading) -> WordReading:
        """Covers a dirty state the city's rules ask to be washed off, and
        makes those rules conditional (D95). Paper cannot be washed."""
        found = self._resolved.get(Layer.LOCAL)
        if found is None or same_substance(
            substance_of(found.material) or "", "paper"
        ):
            return words
        negated = negated_words(self._item)
        said = {*words.uncovered, *words.unrecognized} - negated
        own = self._rules[Layer.LOCAL]
        dirty = taken_once_clean(own, sorted(said))
        # A word more may make it another item: a greasy egg carton.
        if not dirty or said.difference(dirty):
            return words
        self._washed = dirty
        self._rules[Layer.LOCAL] = [
            dataclasses.replace(
                rule, accepted_status=AcceptedStatus.CONDITIONAL
            )
            for rule in own
        ]
        return WordReading(
            tuple(dict.fromkeys((*words.qualifiers, *self._washed))),
            tuple(w for w in words.uncovered if w not in self._washed),
            tuple(w for w in words.unrecognized if w not in self._washed),
        )

    def _named_line(self, pick: _Pick, material: Material) -> _Pick:
        """The line the item's own words name, when a matched alias took
        them ("cereal box" for a paperboard box)."""
        if isinstance(pick, tuple):
            return pick
        return picks_line(pick, self._item, material) or pick

    def _outcome(
        self,
        picks: dict[Layer, _Pick],
        notes: tuple[Note, ...],
        qualifiers: tuple[str, ...],
    ) -> LayeredAnswer | Candidates | NoEvaluation:
        """Candidates when a layer's match is vague (D13) or its rules are
        all qualified lines the item names none of (TR-16); else the
        answer."""
        if self._vague:
            # The candidates come from one layer (D56).
            layer = self._vague[0][0].layer
            candidates = tuple(
                candidate
                for material, rules in self._candidate_rules
                for candidate in self._candidate_lines(
                    material, rules, layer, picks, notes, qualifiers
                )
            )
            asked = Candidates(place=self._place, candidates=candidates)
            # A full list may be cut short, and a second vague layer's
            # rules are in no candidate, so neither settles on one answer.
            whole = (
                len(self._vague) == 1
                and len(self._candidate_rules) < AMBIGUOUS_CAP
            )
            return (_same_answer(candidates) if whole else None) or asked
        for layer, pick in picks.items():
            if isinstance(pick, tuple):
                continue
            material = _material_ref(self._resolved[layer].material)
            return Candidates(
                place=self._place,
                candidates=tuple(
                    Candidate(
                        material,
                        qualifier,
                        self._answer({**picks, layer: rules}, notes),
                    )
                    for qualifier, rules in pick.items()
                ),
            )
        return self._answer(picks, notes)

    def _candidate_lines(
        self,
        material: Material,
        rules: _ByLayer,
        layer: Layer,
        picks: dict[Layer, _Pick],
        notes: tuple[Note, ...],
        qualifiers: tuple[str, ...],
    ) -> tuple[Candidate, ...]:
        """One candidate's lines, or its refusal when none of its own rules
        names a qualifier the item states, as its direct lookup gives
        (AC-30)."""
        own = [
            rule
            for by_layer in (rules, self._rules)
            for layer_rules in by_layer.values()
            for rule in layer_rules
        ]
        if read_words(qualifiers, qualifiers, own).uncovered:
            refusal = NoEvaluation(
                reason=NoEvaluationReason.UNCOVERED_QUALIFIER
            )
            return (Candidate(_material_ref(material), None, refusal),)
        return tuple(
            Candidate(
                _material_ref(material),
                qualifier,
                self._answer(
                    {
                        **picks,
                        **_other_picks(rules, layer, qualifiers),
                        layer: line,
                    },
                    notes,
                    dict.fromkeys(rules, material),
                ),
            )
            for qualifier, line in _lines(pick_rules(rules[layer], qualifiers))
        )

    def _answer(
        self,
        picks: Mapping[Layer, _Pick],
        notes: tuple[Note, ...],
        materials: Mapping[Layer, Material] | None = None,
    ) -> LayeredAnswer | NoEvaluation:
        """The answer from each layer's picked rules, on the layer's
        matched material unless `materials` names another."""
        chosen = {
            layer: r.material for layer, r in self._resolved.items()
        } | dict(materials or {})

        def matched(layer: Layer) -> tuple[MatchedRule, ...]:
            pick = picks.get(layer, ())
            # Lines left on a layer when another layer gives the
            # candidates all travel, so none is hidden.
            rules = (
                pick
                if isinstance(pick, tuple)
                else tuple(r for line in pick.values() for r in line)
            )
            material = chosen.get(layer)
            if material is None:
                return ()
            return tuple(MatchedRule(rule=r, material=material) for r in rules)

        answer = self._use_case.assemble(
            self._place,
            self._local,
            self._state,
            matched(Layer.LOCAL),
            matched(Layer.STATE),
        )
        if isinstance(answer, NoEvaluation):
            return answer
        return dataclasses.replace(
            answer,
            notes=(*answer.notes, *notes, Note(NoteCode.HAULER_MAY_DIFFER)),
        )


def _same_answer(candidates: Sequence[Candidate]) -> LayeredAnswer | None:
    """The one answer every candidate gives, word for word, so there is
    nothing to ask; None when any part but the material differs, or when a
    candidate holds only under its qualifier."""
    if any(c.qualifier is not None for c in candidates):
        return None
    answers = [c.outcome for c in candidates]
    first = answers[0] if answers else None
    if not isinstance(first, LayeredAnswer):
        return None

    def said(answer: LayeredAnswer) -> LayeredAnswer:
        return dataclasses.replace(
            answer,
            layers=tuple(
                dataclasses.replace(s, material=first.layers[0].material)
                for s in answer.layers
            ),
        )

    same = all(
        isinstance(a, LayeredAnswer) and said(a) == said(first) for a in answers
    )
    return first if same else None


def _lines(pick: _Pick) -> list[tuple[str | None, tuple[Rule, ...]]]:
    """A candidate's deciding rules as one unqualified line, or one line
    per qualifier (TR-16)."""
    if isinstance(pick, tuple):
        return [(None, pick)]
    return list(pick.items())


def _other_picks(
    rules: _ByLayer,
    layer: Layer,
    qualifiers: tuple[str, ...],
) -> dict[Layer, _Pick]:
    """A candidate's deciding rules on each layer but the one giving the
    candidates."""
    return {
        other: pick_rules(found, qualifiers)
        for other, found in rules.items()
        if other is not layer
    }


def _names(resolved: Resolved) -> tuple[str, ...]:
    """The matched material's name and the matched alias."""
    if resolved.alias is None:
        return (resolved.material.canonical_name,)
    return (resolved.material.canonical_name, resolved.alias.alias)


def _analogy_of(resolved: Resolved) -> tuple[str, ...]:
    if resolved.alias is None:
        return ()
    return analogy_words(resolved.alias, resolved.material)


def _not_found(item: str, matches: Sequence[_LayerMatch]) -> ItemLookup:
    closest = dict.fromkeys(
        material.canonical_name
        for m in matches
        if isinstance(m.match, Uncertain)
        for material in m.match.closest
    )
    unrecognized = tuple(
        dict.fromkeys(w for w in words_of(item) if w not in QUALIFIER_STOPWORDS)
    )
    return ItemLookup(
        Reading(item, unrecognized=unrecognized),
        NoEvaluation(
            reason=NoEvaluationReason.UNCERTAIN_MATERIAL,
            closest=tuple(closest)[:_CLOSEST_CAP],
        ),
    )


def _kind(
    outcome: LayeredAnswer | Candidates | PlaceCandidates | NoEvaluation,
) -> str:
    if isinstance(outcome, NoEvaluation):
        return outcome.reason
    if isinstance(outcome, Candidates):
        return "candidates"
    if isinstance(outcome, PlaceCandidates):
        return NoEvaluationReason.AMBIGUOUS_PLACE
    return outcome.status


def _ref(place: Jurisdiction) -> PlaceRef:
    return PlaceRef(name=place.name, slug=place.slug)


def _material_ref(material: Material) -> MaterialRef:
    return MaterialRef(material.canonical_name, material.slug)
