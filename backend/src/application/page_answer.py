"""The layered answer a page shows for one material in one place: the one
`check_item` gives when the material's name is asked there (INV-PROD-003).

Read-only, from approved rules alone; no model is called (AC-10).
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from src.application.look_up_item import LayerReads, match_on_layer
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionType,
)
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo
from src.domain.knowledge_base.material import Material
from src.domain.knowledge_base.material_normalizer import MaterialNormalizer
from src.domain.knowledge_base.normalization_result import (
    Ambiguous,
    Resolved,
)
from src.domain.knowledge_base.rule import Rule
from src.domain.retrieval.evaluated_answer import NoEvaluation
from src.domain.retrieval.layered_answer import (
    Layer,
    LayeredAnswer,
    MatchedRule,
    PlaceRef,
)
from src.domain.retrieval.qualifiers import analogy_words, pick_rules

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PageReads:
    places: JurisdictionRepo
    layers: LayerReads
    normalizer: MaterialNormalizer


@dataclass(frozen=True, slots=True)
class QualifiedLinesOnly:
    """A layer holds only qualified lines: `check_item` lists them as
    candidates (TR-16), so the page states no single answer."""


type PageAnswer = LayeredAnswer | NoEvaluation | QualifiedLinesOnly


def build_page_answer(
    place: Jurisdiction, material: Material, today: date, reads: PageReads
) -> PageAnswer:
    """The local layer is the page's material in the page's place; the
    state layer is the state material its name matches (D56)."""
    state = next(
        (
            p
            for p in reads.places.find_layers(place.slug)[1:]
            if p.type is JurisdictionType.STATE
        ),
        None,
    )
    local_rules = _matched(
        reads.layers.rules.find_all_for(place.id, material.id), (), material
    )
    state_rules: tuple[MatchedRule, ...] | None = ()
    if state is not None:
        match = match_on_layer(
            material.canonical_name, Layer.STATE, state, reads.normalizer
        ).match
        if isinstance(match, Ambiguous):
            # TR-22: no state material is picked for the page.
            logger.warning(
                "page_answer: material=%s matches %d state materials;"
                + " no state layer stated",
                material.slug,
                len(match.candidates),
            )
        elif isinstance(match, Resolved):
            state_rules = _matched(
                reads.layers.rules.find_all_for(state.id, match.material.id),
                ()
                if match.alias is None
                else analogy_words(match.alias, match.material),
                match.material,
            )
    if local_rules is None or state_rules is None:
        return QualifiedLinesOnly()
    return reads.layers.assemble(
        PlaceRef(name=place.name, slug=place.slug),
        place,
        state,
        local_rules,
        state_rules,
        today,
    )


def _matched(
    rules: list[Rule], words: tuple[str, ...], material: Material
) -> tuple[MatchedRule, ...] | None:
    """A layer's deciding rules; None when it holds only qualified lines."""
    pick: tuple[Rule, ...] | Mapping[str, tuple[Rule, ...]] = pick_rules(
        rules, words
    )
    if not isinstance(pick, tuple):
        return None
    return tuple(MatchedRule(rule=r, material=material) for r in pick)
