"""LookUpItem: what to do with an item in a place, from its stored layers.

Read-only: the lookup calls repo finders alone and no model (TR-14,
INV-AUTH-001, INV-OPS-001). The item is matched on each layer separately,
by name and approved alias (D56).
"""

import logging
import time
from collections.abc import Callable
from datetime import date

from src.domain.knowledge_base.catch_all import CatchAllLine
from src.domain.knowledge_base.catch_all_repo import CatchAllRepo
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionType,
)
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo
from src.domain.knowledge_base.material_repo import MaterialRepo
from src.domain.knowledge_base.rule import AcceptedStatus
from src.domain.knowledge_base.rule_repo import RuleRepo
from src.domain.knowledge_base.source import SourceDocument, SourceId
from src.domain.knowledge_base.source_repo import SourceRepo
from src.domain.retrieval.completeness import check_complete
from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layer_selection import select_layers
from src.domain.retrieval.layered_answer import (
    Layer,
    LayeredAnswer,
    LayerRules,
    MatchedRule,
    PlaceRef,
)
from src.domain.retrieval.location_resolver import resolve_location

logger = logging.getLogger(__name__)


def match_on_layer(
    text: str,
    place: Jurisdiction,
    materials: MaterialRepo,
    rules: RuleRepo,
) -> tuple[MatchedRule, ...] | NoEvaluation:
    """The item's current unqualified rules on one place's layer.

    The layer's matches are the materials named `text` that hold a
    current rule there (D56). More than one match, a match that is a
    parent material, or a match held only by qualified rules is refused
    as AMBIGUOUS_MATERIAL until Story 3: the layer names the item, so it
    must not fall through to the catch-all.
    """
    named = materials.find_by_name(text)
    held = [
        (material, found)
        for material in named
        if (found := rules.find_all_for(place.id, material.id))
    ]
    if not held:
        return ()
    parents = {m.parent_id for m in materials.all_materials()}
    if len(held) > 1 or held[0][0].id in parents:
        return NoEvaluation(reason=NoEvaluationReason.AMBIGUOUS_MATERIAL)
    material, found = held[0]
    unqualified = tuple(
        MatchedRule(rule=rule, material=material)
        for rule in found
        if rule.qualifier is None
    )
    if not unqualified:
        return NoEvaluation(reason=NoEvaluationReason.AMBIGUOUS_MATERIAL)
    return unqualified


class LookUpItem:
    def __init__(  # one finder port per stored aggregate the answer reads
        self,
        *,
        jurisdiction_repo: JurisdictionRepo,
        material_repo: MaterialRepo,
        rule_repo: RuleRepo,
        source_repo: SourceRepo,
        catch_all_repo: CatchAllRepo,
        today: Callable[[], date],
    ) -> None:
        self._places: JurisdictionRepo = jurisdiction_repo
        self._materials: MaterialRepo = material_repo
        self._rules: RuleRepo = rule_repo
        self._sources: SourceRepo = source_repo
        self._catch_alls: CatchAllRepo = catch_all_repo
        self._today: Callable[[], date] = today

    def execute(self, item: str, location: str) -> LayeredAnswer | NoEvaluation:
        started = time.perf_counter()
        result = self._look_up(item, location)
        logger.info(
            "look_up_item: outcome=%s item_len=%d duration_ms=%.1f",
            result.reason
            if isinstance(result, NoEvaluation)
            else result.status,
            len(item),
            (time.perf_counter() - started) * 1000,
        )
        return result

    def _look_up(
        self, item: str, location: str
    ) -> LayeredAnswer | NoEvaluation:
        slug = resolve_location(location)
        layers = self._places.find_layers(slug) if slug is not None else []
        if not layers:
            return NoEvaluation(reason=NoEvaluationReason.OUT_OF_JURISDICTION)
        local = layers[0]
        state = next(
            (p for p in layers[1:] if p.type is JurisdictionType.STATE), None
        )

        local_rules = match_on_layer(item, local, self._materials, self._rules)
        if isinstance(local_rules, NoEvaluation):
            return local_rules
        state_rules: tuple[MatchedRule, ...] | NoEvaluation = ()
        if state is not None:
            state_rules = match_on_layer(
                item, state, self._materials, self._rules
            )
        if isinstance(state_rules, NoEvaluation):
            return state_rules

        own_sources = self._sources.find_for_jurisdiction(local.id)
        catch_all = self._catch_all(own_sources)
        sources = self._sources_of(local_rules + state_rules, own_sources)
        answer = select_layers(
            LayerRules(place=_ref(local), rules=local_rules),
            # With no state layer stored, the state place is never stated.
            LayerRules(place=_ref(state or local), rules=state_rules),
            catch_all,
            bool(self._rules.find_for_jurisdiction(local.id)),
            local.help_url,
            sources,
            self._today(),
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
            line = self._catch_alls.find_for_source(source.id)
            if line is not None:
                return line
        return None

    def _sources_of(
        self,
        matched: tuple[MatchedRule, ...],
        own_sources: list[SourceDocument],
    ) -> dict[SourceId, SourceDocument]:
        sources = {s.id: s for s in own_sources}
        for source_id in {m.rule.source_document_id for m in matched}:
            if source_id not in sources:
                found = self._sources.find_by_id(source_id)
                if found is not None:
                    sources[source_id] = found
        return sources


def _ref(place: Jurisdiction) -> PlaceRef:
    return PlaceRef(name=place.name, slug=place.slug)
