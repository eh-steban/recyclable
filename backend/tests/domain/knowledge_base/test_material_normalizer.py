"""Domain-service tests for MaterialNormalizerService.

Pure tests: MemMaterialAliasSearch + MemMaterialRepo. No mocks, no
MagicMock, no SQLAlchemy Session.

Covers every resolution branch:
  - A name or alias the text contains, the longest winning
  - Trigram resolve (single + clear gap)
  - Trigram ambiguous (close cluster, cap=5)
  - Multi-alias same-material max-collapse (contract documented on port)
  - A miss, with the closest materials
  - Orphaned alias -> Uncertain + ERROR log
  - Boundary-equality cases (value exactly at threshold, at gap)
  - Fewer-than-2-loadable fall-throughs
  - A parent material's children as candidates
"""

import dataclasses
import logging
import uuid

import pytest

from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import (
    Material,
    MaterialAlias,
    MaterialCategory,
    MaterialId,
)
from src.domain.knowledge_base.material_normalizer import (
    TRIGRAM_SIMILARITY_GAP,
    TRIGRAM_SIMILARITY_THRESHOLD,
    MaterialNormalizerService,
)
from src.domain.knowledge_base.normalization_result import (
    Ambiguous,
    Resolved,
    Uncertain,
)
from src.domain.knowledge_base.taxonomy import kind_of
from tests.utils.builders.knowledge_base import make_jurisdiction, make_rule
from tests.utils.fakes.material_alias_search import MemMaterialAliasSearch
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo

# ---------------------------------------------------------------------------
# Shared material IDs
# ---------------------------------------------------------------------------

_MAT_A_ID = MaterialId(uuid.uuid4())
_MAT_B_ID = MaterialId(uuid.uuid4())
_MAT_C_ID = MaterialId(uuid.uuid4())
_PLACE = JurisdictionId(uuid.uuid4())


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mat(material_id: MaterialId, name: str = "Test") -> Material:
    return Material(
        id=material_id,
        canonical_name=name,
        slug=name.lower().replace(" ", "-"),
        category=MaterialCategory.OTHER,
    )


def _on_place(materials: list[Material]) -> MemMaterialRepo:
    """The materials, each with a rule on _PLACE."""
    rules = MemRuleRepo()
    repo = MemMaterialRepo(rules)
    for material in materials:
        repo.save(material)
        rules.save(make_rule(jurisdiction_id=_PLACE, material_id=material.id))
    return repo


def _build_service(
    rows: list[tuple[MaterialId, float]],
    materials: list[Material],
) -> MaterialNormalizerService:
    """Assemble a MaterialNormalizerService with in-memory ports."""
    repo = _on_place(materials)
    return MaterialNormalizerService(
        alias_search=MemMaterialAliasSearch(rows), material_lookup=repo
    )


# ===========================================================================
# Trigram -- Resolved
# ===========================================================================


class TestTrigramResolved:
    """Step 1 resolves when top_sim >= threshold AND gap >= TRIGRAM_SIM_GAP."""

    def test_trigram_resolve_single_row(self) -> None:
        """Single alias row above threshold returns Resolved."""
        mat_a = _mat(_MAT_A_ID, "Cardboard")
        svc = _build_service(
            rows=[(_MAT_A_ID, 0.85)],
            materials=[mat_a],
        )

        result = svc.normalize("cardboard", _PLACE)

        assert isinstance(result, Resolved)
        assert result.material == mat_a

    def test_trigram_resolve_clear_gap_over_second(self) -> None:
        """Two distinct materials: top dominates by >= the gap."""
        mat_a = _mat(_MAT_A_ID, "Cardboard")
        mat_b = _mat(_MAT_B_ID, "Carpet")
        # gap = 0.85 - 0.65 = 0.20 >= TRIGRAM_SIMILARITY_GAP (0.15)
        svc = _build_service(
            rows=[(_MAT_A_ID, 0.85), (_MAT_B_ID, 0.65)],
            materials=[mat_a, mat_b],
        )

        result = svc.normalize("cardboard", _PLACE)

        assert isinstance(result, Resolved)
        assert result.material == mat_a

    def test_trigram_resolve_gap_exactly_at_threshold(self) -> None:
        """Gap exactly equal to TRIGRAM_SIMILARITY_GAP resolves (inclusive)."""
        mat_a = _mat(_MAT_A_ID, "Glass")
        mat_b = _mat(_MAT_B_ID, "Grass")
        top_sim = TRIGRAM_SIMILARITY_THRESHOLD + 0.1
        second_sim = top_sim - TRIGRAM_SIMILARITY_GAP  # gap == exactly
        svc = _build_service(
            rows=[(_MAT_A_ID, top_sim), (_MAT_B_ID, second_sim)],
            materials=[mat_a, mat_b],
        )

        result = svc.normalize("glass", _PLACE)

        assert isinstance(result, Resolved)
        assert result.material == mat_a

    def test_trigram_sim_exactly_at_threshold_gap_sufficient(self) -> None:
        """top_sim == TRIGRAM_SIMILARITY_THRESHOLD (boundary inclusive)."""
        mat_a = _mat(_MAT_A_ID, "Plastic")
        mat_b = _mat(_MAT_B_ID, "Elastic")
        top_sim = TRIGRAM_SIMILARITY_THRESHOLD  # exactly at threshold
        second_sim = 0.0  # gap is huge
        svc = _build_service(
            rows=[(_MAT_A_ID, top_sim), (_MAT_B_ID, second_sim)],
            materials=[mat_a, mat_b],
        )

        result = svc.normalize("plastic", _PLACE)

        assert isinstance(result, Resolved)


# ===========================================================================
# Trigram -- Ambiguous
# ===========================================================================


class TestTrigramAmbiguous:
    """Step 1 -> Ambiguous when top >= threshold but gap < TRIGRAM_SIM_GAP,
    and the text nearly spells each candidate's name."""

    def test_trigram_ambiguous_tight_cluster(self) -> None:
        """Two materials above threshold, gap < TRIGRAM_SIMILARITY_GAP."""
        mat_a = _mat(_MAT_A_ID, "Plastic tub")
        mat_b = _mat(_MAT_B_ID, "Plastic tubs")
        # gap = 0.72 - 0.65 = 0.07 < TRIGRAM_SIMILARITY_GAP (0.15)
        svc = _build_service(
            rows=[(_MAT_A_ID, 0.72), (_MAT_B_ID, 0.65)],
            materials=[mat_a, mat_b],
        )

        result = svc.normalize("plastic tubb", _PLACE)

        assert isinstance(result, Ambiguous)
        assert mat_a in result.candidates
        assert mat_b in result.candidates

    def test_trigram_ambiguous_gap_just_below_threshold(self) -> None:
        """Gap is (TRIGRAM_SIMILARITY_GAP - epsilon) -> Ambiguous."""
        mat_a = _mat(_MAT_A_ID, "Paper")
        mat_b = _mat(_MAT_B_ID, "Papers")
        top_sim = 0.80
        second_sim = top_sim - (TRIGRAM_SIMILARITY_GAP - 0.01)
        svc = _build_service(
            rows=[(_MAT_A_ID, top_sim), (_MAT_B_ID, second_sim)],
            materials=[mat_a, mat_b],
        )

        result = svc.normalize("papr", _PLACE)

        assert isinstance(result, Ambiguous)

    def test_trigram_ambiguous_caps_candidates_at_five(self) -> None:
        """Ambiguous result caps returned candidates at 5."""
        mat_ids = [MaterialId(uuid.uuid4()) for _ in range(7)]
        materials = [_mat(mid, f"Material{i}") for i, mid in enumerate(mat_ids)]
        # All above threshold, all close together (gap < TRIGRAM_SIMILARITY_GAP)
        rows = [(mid, 0.70 - i * 0.01) for i, mid in enumerate(mat_ids)]

        svc = _build_service(rows=rows, materials=materials)

        result = svc.normalize("material", _PLACE)

        assert isinstance(result, Ambiguous)
        assert len(result.candidates) <= 5


# ===========================================================================
# Trigram -- a miss
# ===========================================================================


class TestTrigramMiss:
    """Below TRIGRAM_SIMILARITY_THRESHOLD the text is a miss (D14)."""

    def test_trigram_miss_no_rows(self) -> None:
        """Zero similarity rows is Uncertain with no closest material."""
        svc = _build_service(rows=[], materials=[])

        result = svc.normalize("xyzunknown", _PLACE)

        assert result == Uncertain()

    def test_trigram_miss_low_similarity(self) -> None:
        """top_sim just below TRIGRAM_SIMILARITY_THRESHOLD is a miss."""
        mat_a = _mat(_MAT_A_ID, "Foil")
        top_sim = TRIGRAM_SIMILARITY_THRESHOLD - 0.01  # just below
        svc = _build_service(rows=[(_MAT_A_ID, top_sim)], materials=[mat_a])

        result = svc.normalize("foi", _PLACE)

        assert result == Uncertain(closest=(mat_a,))

    def test_trigram_threshold_boundary_just_below_is_a_miss(
        self,
    ) -> None:
        """top_sim exactly at (TRIGRAM_SIMILARITY_THRESHOLD - epsilon)."""
        top_sim = TRIGRAM_SIMILARITY_THRESHOLD - 0.001
        svc = _build_service(rows=[(_MAT_A_ID, top_sim)], materials=[])

        result = svc.normalize("met", _PLACE)

        assert result == Uncertain()


# ===========================================================================
# Multi-alias same-material max-collapse (contract test)
# ===========================================================================


class TestMultiAliasSameMaterialCollapse:
    """Multiple aliases for the same material: only max sim is used.

    The SQL query (PgMaterialAliasSearch) groups by material_id and
    takes MAX(similarity). The domain service relies on this -- the
    MemMaterialAliasSearch receives pre-collapsed rows. These tests
    verify the domain service's behavior given correctly-collapsed input
    (the contract documented on MaterialAliasSearch.search()).
    """

    def test_same_material_max_used_resolves(self) -> None:
        """Pre-collapsed rows: mat_a wins 0.90, mat_b at 0.75.
        Gap=0.15 >= TRIGRAM_SIMILARITY_GAP -> Resolved."""
        mat_a = _mat(_MAT_A_ID, "Cardboard")
        mat_b = _mat(_MAT_B_ID, "CardBox")
        # Already collapsed: max alias similarity for mat_a is 0.90
        svc = _build_service(
            rows=[(_MAT_A_ID, 0.90), (_MAT_B_ID, 0.75)],
            materials=[mat_a, mat_b],
        )

        result = svc.normalize("cardboard", _PLACE)

        # Gap = 0.15 which is exactly at TRIGRAM_SIMILARITY_GAP -> Resolved
        assert isinstance(result, Resolved)
        assert result.material == mat_a

    def test_single_material_no_false_ambiguity(self) -> None:
        """Without collapse, two aliases for same material would look
        ambiguous. With collapse, only one row per material_id appears."""
        mat_a = _mat(_MAT_A_ID, "Plastic")
        # Already collapsed: one row for mat_a
        svc = _build_service(
            rows=[(_MAT_A_ID, 0.88)],
            materials=[mat_a],
        )

        result = svc.normalize("plastic", _PLACE)

        assert isinstance(result, Resolved)
        assert result.material == mat_a


# ===========================================================================
# Trigram -- Orphaned alias
# ===========================================================================


class TestTrigramOrphanedAlias:
    """Trigram gap-sufficient: Uncertain when material lookup returns None."""

    def test_orphaned_alias_gap_sufficient_returns_uncertain(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """top material with gap >= TRIGRAM_SIMILARITY_GAP but
        find_by_id returns None (orphaned alias row) -> Uncertain + ERROR."""
        orphan_id = MaterialId(uuid.uuid4())
        # material_id has an alias row but no material row in the repo
        svc = _build_service(
            rows=[(orphan_id, 0.85)],
            materials=[],  # no material row for orphan_id
        )

        with caplog.at_level(logging.ERROR):
            result = svc.normalize("cardboard", _PLACE)

        assert isinstance(result, Uncertain)
        # ERROR log must surface the orphaned alias
        assert any(
            "orphaned alias" in r.message.lower()
            for r in caplog.records
            if r.levelno == logging.ERROR
        )


# ===========================================================================
# Trigram -- Ambiguous close-cluster with fewer than 2 loadable
# ===========================================================================


class TestTrigramAmbiguousFewerThanTwoLoadable:
    """Close-cluster falls back when fewer than 2 candidates load."""

    def test_exactly_one_loadable_returns_resolved(self) -> None:
        """Close cluster (gap < TRIGRAM_SIMILARITY_GAP) with exactly 1
        loadable candidate -> Resolved(candidates[0])."""
        mat_a = _mat(_MAT_A_ID, "Cardboard")
        orphan_id = MaterialId(uuid.uuid4())

        # Both above threshold, gap < TRIGRAM_SIMILARITY_GAP -> close cluster
        # Only mat_a has a material row; orphan_id does not
        svc = _build_service(
            rows=[(_MAT_A_ID, 0.72), (orphan_id, 0.68)],
            materials=[mat_a],
        )

        result = svc.normalize("cardboard", _PLACE)

        assert isinstance(result, Resolved)
        assert result.material == mat_a

    def test_zero_loadable_returns_uncertain(self) -> None:
        """Close cluster (gap < TRIGRAM_SIMILARITY_GAP) with 0 loadable
        candidates -> Uncertain."""
        orphan_a = MaterialId(uuid.uuid4())
        orphan_b = MaterialId(uuid.uuid4())

        svc = _build_service(
            rows=[(orphan_a, 0.72), (orphan_b, 0.68)],
            materials=[],  # neither alias has a material row
        )

        result = svc.normalize("cardboard", _PLACE)

        assert isinstance(result, Uncertain)

    def test_orphaned_alias_in_cluster_logs_error(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Close-cluster orphaned alias is logged at ERROR, matching the
        Resolved-path behavior (symmetric data-integrity surfacing)."""
        mat_a = _mat(_MAT_A_ID, "Cardboard")
        orphan_id = MaterialId(uuid.uuid4())

        svc = _build_service(
            rows=[(_MAT_A_ID, 0.72), (orphan_id, 0.68)],
            materials=[mat_a],  # orphan_id has no material row
        )

        with caplog.at_level(logging.ERROR):
            _ = svc.normalize("cardbord", _PLACE)

        assert any(
            "orphaned alias" in r.getMessage().lower()
            and str(orphan_id) in r.getMessage()
            for r in caplog.records
        )


# ===========================================================================
# The user's own words (AC-27, AC-29, AC-31)
# ===========================================================================


def _words_service(
    rows: list[tuple[MaterialId, float]],
    materials: list[Material],
    aliases: tuple[MaterialAlias, ...] = (),
) -> MaterialNormalizerService:
    repo = _on_place(materials)
    for alias in aliases:
        repo.save_alias(alias)
    return MaterialNormalizerService(
        alias_search=MemMaterialAliasSearch(rows), material_lookup=repo
    )


def test_misspelling_resolves_to_its_material() -> None:
    can = _mat(_MAT_A_ID, "aluminum can")
    svc = _words_service(rows=[(_MAT_A_ID, 0.8)], materials=[can])

    result = svc.normalize("alumnium can", _PLACE)

    assert result == Resolved(material=can)


def test_a_question_word_is_no_misspelling_of_an_item() -> None:
    can = _mat(_MAT_A_ID, "steel can")
    svc = _words_service(
        rows=[(_MAT_A_ID, 0.8)],
        materials=[can],
        aliases=(MaterialAlias(_MAT_A_ID, "tin can"),),
    )

    result = svc.normalize("can this go in the garbage can", _PLACE)

    assert result == Uncertain(closest=(can,))


def test_alias_on_parent_returns_children_as_candidates() -> None:
    parent = _mat(_MAT_A_ID, "paper container")
    pizza = dataclasses.replace(
        _mat(_MAT_B_ID, "pizza box"), parent_id=parent.id
    )
    shipping = dataclasses.replace(
        _mat(_MAT_C_ID, "shipping box"), parent_id=parent.id
    )
    svc = _words_service(
        rows=[],
        materials=[parent, pizza, shipping],
        aliases=(MaterialAlias(parent.id, "box"),),
    )

    result = svc.normalize("box", _PLACE)

    assert isinstance(result, Ambiguous)
    assert set(result.candidates) == {pizza, shipping}


def test_miss_returns_closest_materials() -> None:
    foil = _mat(_MAT_A_ID, "aluminum foil")
    film = _mat(_MAT_B_ID, "plastic film")
    svc = _words_service(
        rows=[(_MAT_A_ID, 0.4), (_MAT_B_ID, 0.2)], materials=[foil, film]
    )

    result = svc.normalize("fol", _PLACE)

    assert result == Uncertain(closest=(foil, film))


def test_leftover_words_are_returned() -> None:
    jar = _mat(_MAT_A_ID, "glass jar")
    pizza = _mat(_MAT_B_ID, "pizza box")
    gift = MaterialAlias(pizza.id, "soiled gift box", analogy=True)
    svc = _words_service(rows=[], materials=[jar, pizza], aliases=(gift,))

    by_name = svc.normalize("Chipped glass jar", _PLACE)
    by_alias = svc.normalize("my soiled gift box", _PLACE)

    assert by_name == Resolved(material=jar, alias=None, leftover=("chipped",))
    assert by_alias == Resolved(material=pizza, alias=gift, leftover=("my",))


def test_a_query_naming_another_substance_is_not_the_material() -> None:
    straw = dataclasses.replace(
        _mat(_MAT_A_ID, "plastic straw"), form="straw", made_of="plastic"
    )
    alias = MaterialAlias(straw.id, "straw")
    svc = _words_service(rows=[], materials=[straw], aliases=(alias,))

    paper = svc.normalize("paper straw", _PLACE)
    bendy = svc.normalize("bendy straw", _PLACE)

    assert paper == Uncertain(closest=(straw,))
    assert bendy == Resolved(material=straw, alias=alias, leftover=("bendy",))


def test_a_plastic_grocery_bag_is_no_kraft_packaging() -> None:
    kraft = _mat(_MAT_A_ID, "kraft packaging")
    alias = MaterialAlias(kraft.id, "grocery bag")
    svc = _words_service(rows=[], materials=[kraft], aliases=(alias,))

    plastic = svc.normalize("plastic grocery bag", _PLACE)
    paper = svc.normalize("paper grocery bag", _PLACE)

    assert plastic == Uncertain(closest=(kraft,))
    assert paper == Resolved(material=kraft, alias=alias, leftover=("paper",))


@pytest.mark.parametrize(
    ("name", "made_of", "alias", "query"),
    [
        ("glass jar", "glass", None, "glass jar with metal lid"),
        ("glass jar", "glass", "jar", "metal lid on a jar"),
        ("aluminum can", "aluminum", None, "aluminum can in a plastic bag"),
        ("aluminum foil", "aluminum", "foil", "tin foil"),
        ("steel can", "steel", "food can", "pet food can"),
    ],
)
def test_a_substance_said_of_something_else_does_not_refuse_the_item(
    name: str, made_of: str, alias: str | None, query: str
) -> None:
    item = dataclasses.replace(_mat(_MAT_A_ID, name), made_of=made_of)
    aliases = (MaterialAlias(item.id, alias),) if alias else ()
    svc = _words_service(rows=[], materials=[item], aliases=aliases)

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Resolved)
    assert result.material == item


def _placed(*names: str) -> list[Material]:
    """Materials in the taxonomy, as approval stores them."""
    return [
        dataclasses.replace(
            _mat(MaterialId(uuid.uuid4()), name),
            form=kind_of(name).form,
            made_of=kind_of(name).made_of,
        )
        for name in names
    ]


_HOUSEHOLD = (
    "paper phone book",
    "book",
    "plastic straw",
    "metal straw",
    "plastic bottle",
)


@pytest.mark.parametrize(
    ("query", "closest"),
    [
        ("paper straw", {"plastic straw", "metal straw"}),
        # "Book" is in it too, but a phone book is the nearer item.
        ("phone book", {"paper phone book", "book"}),
    ],
)
def test_a_form_of_another_substance_is_only_the_closest(
    query: str, closest: set[str]
) -> None:
    svc = _words_service(rows=[], materials=_placed(*_HOUSEHOLD))

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Uncertain)
    assert {m.canonical_name for m in result.closest} == closest


def test_an_alias_by_the_items_bare_name_beats_a_shorter_name() -> None:
    book, phone_book = _placed("book", "paper phone book")
    alias = MaterialAlias(phone_book.id, "phone book")
    svc = _words_service(
        rows=[], materials=[book, phone_book], aliases=(alias,)
    )

    result = svc.normalize("my phone book", _PLACE)

    assert result == Resolved(phone_book, alias, ("my",))
    assert svc.normalize("book", _PLACE) == Resolved(book)


def test_an_item_of_a_known_form_is_not_answered_by_its_substance() -> None:
    paper, straw = _placed("paper", "plastic straw")
    svc = _words_service(rows=[], materials=[paper, straw])

    assert svc.normalize("paper straw", _PLACE) == Uncertain(
        closest=(paper, straw)
    )
    assert svc.normalize("shredded paper", _PLACE) == Resolved(
        paper, None, ("shredded",)
    )


@pytest.mark.parametrize(
    "query",
    [
        "can I recycle paper",
        "is paper something I can recycle",
        "paper in a bag",
    ],
)
def test_a_form_the_substance_does_not_describe_leaves_its_answer(
    query: str,
) -> None:
    paper, *others = _placed("paper", "aluminum can", "plastic bag")
    svc = _words_service(rows=[], materials=[paper, *others])

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Resolved)
    assert result.material == paper


def test_an_alias_naming_a_substance_and_a_form_is_an_exact_match() -> None:
    cardboard, box = _placed("cardboard", "plastic box")
    alias = MaterialAlias(cardboard.id, "cardboard box")
    svc = _words_service(rows=[], materials=[cardboard, box], aliases=(alias,))

    assert svc.normalize("cardboard box", _PLACE) == Resolved(cardboard, alias)


def test_a_plural_is_the_same_item_as_its_name() -> None:
    glass, bottle, straw = _placed("glass", "glass bottle", "plastic straw")
    alias = MaterialAlias(straw.id, "straw")
    svc = _words_service(
        rows=[], materials=[glass, bottle, straw], aliases=(alias,)
    )

    assert svc.normalize("glass bottles", _PLACE) == Resolved(bottle)
    assert svc.normalize("paper straws", _PLACE) == Uncertain(closest=(straw,))


@pytest.mark.parametrize("query", ["magazine", "old magazines"])
def test_a_magazine_is_always_paper(query: str) -> None:
    [magazine] = _placed("paper magazine")
    svc = _words_service(rows=[], materials=[magazine])

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Resolved)
    assert result.material == magazine
    assert svc.normalize("metal magazine", _PLACE) == Uncertain(
        closest=(magazine,)
    )


@pytest.mark.parametrize(
    "query", ["shredded newspaper", "greasy shredded office paper"]
)
def test_a_shredded_paper_good_is_never_answered_as_the_whole_one(
    query: str,
) -> None:
    shredded, *others = _placed(
        "shredded paper", "paper newspaper", "office paper"
    )
    svc = _words_service(rows=[], materials=[shredded, *others])

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Uncertain)
    assert result.closest[0] == shredded
    assert svc.normalize("shredded paper", _PLACE) == Resolved(shredded)


def test_plain_paper_keeps_the_word_shredded_for_its_rules() -> None:
    [paper] = _placed("paper")
    svc = _words_service(rows=[], materials=[paper])

    assert svc.normalize("shredded paper", _PLACE) == Resolved(
        paper, None, ("shredded",)
    )


def test_an_item_for_newspapers_is_no_newspaper() -> None:
    newspaper, bag = _placed("paper newspaper", "plastic bag")
    svc = _words_service(rows=[], materials=[newspaper, bag])

    result = svc.normalize("newspaper bag", _PLACE)

    assert isinstance(result, Uncertain)
    assert set(result.closest) == {newspaper, bag}


def test_an_item_a_plain_newspaper_goes_in_is_no_newspaper() -> None:
    newspaper = _mat(_MAT_A_ID, "newspaper")
    paper = _mat(_MAT_B_ID, "paper")
    alias = MaterialAlias(paper.id, "newspaper")
    svc = _words_service(
        rows=[], materials=[newspaper, paper], aliases=(alias,)
    )

    assert svc.normalize("newspaper bag", _PLACE) == Uncertain(
        closest=(newspaper,)
    )
    assert svc.normalize("newspaper in a bag", _PLACE) == Resolved(
        newspaper, None, ("in", "a", "bag")
    )


def test_a_materials_own_name_beats_the_same_words_as_an_alias() -> None:
    jar, bottle = _placed("glass jar", "glass bottle")
    alias = MaterialAlias(bottle.id, "glass jar")
    svc = _words_service(rows=[], materials=[bottle, jar], aliases=(alias,))

    assert svc.normalize("glass jars", _PLACE) == Resolved(jar)


def test_two_items_named_apart_are_both_offered() -> None:
    jar, lid, bottle = _placed("glass jar", "metal lid", "glass bottle")
    alias = MaterialAlias(bottle.id, "glass jar")
    svc = _words_service(
        rows=[], materials=[bottle, jar, lid], aliases=(alias,)
    )

    result = svc.normalize("glass jar with metal lid", _PLACE)

    assert isinstance(result, Ambiguous)
    assert set(result.candidates) == {jar, lid}


def test_a_child_beats_the_parent_sharing_its_alias() -> None:
    [metal] = _placed("metal can")
    steel = dataclasses.replace(_placed("steel can")[0], parent_id=metal.id)
    aliases = tuple(MaterialAlias(m.id, "soup can") for m in (metal, steel))
    svc = _words_service(rows=[], materials=[metal, steel], aliases=aliases)

    assert svc.normalize("soup can", _PLACE) == Resolved(steel, aliases[1])
    # The words spell the parent, and the child still answers for it.
    assert svc.normalize("metal soup can", _PLACE) == Resolved(
        steel, aliases[1], ("metal",)
    )


def test_of_two_sharing_an_alias_the_one_the_words_spell_is_matched() -> None:
    bottle, mixed = _placed("plastic bottle", "clear PET bottle, jar and lid")
    aliases = tuple(
        MaterialAlias(m.id, "water bottle") for m in (bottle, mixed)
    )
    svc = _words_service(rows=[], materials=[mixed, bottle], aliases=aliases)

    spelled = svc.normalize("plastic water bottle", _PLACE)
    vague = svc.normalize("water bottle", _PLACE)

    assert spelled == Resolved(bottle, aliases[0], ("plastic",))
    assert isinstance(vague, Ambiguous)


@pytest.mark.parametrize(
    "query",
    [
        "water bottle with metal cap",
        "water bottle with plastic cap",
        "metal cap on a water bottle",
        "non plastic water bottle",
        "water bottle, not plastic",
        "plastic or metal water bottle",
        "metal and plastic water bottle",
        "plastic-free water bottle",
    ],
)
def test_a_substance_not_said_of_the_item_picks_no_material(
    query: str,
) -> None:
    bottles = _placed("plastic bottle", "metal bottle")
    aliases = tuple(MaterialAlias(m.id, "water bottle") for m in bottles)
    svc = _words_service(rows=[], materials=bottles, aliases=aliases)

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Ambiguous)
    assert set(result.candidates) == set(bottles)


def test_an_own_name_does_not_beat_an_alias_the_words_spell() -> None:
    plain, paper = _placed("coffee cup", "paper cup")
    alias = MaterialAlias(paper.id, "coffee cup")
    svc = _words_service(rows=[], materials=[plain, paper], aliases=(alias,))

    result = svc.normalize("paper coffee cup", _PLACE)

    assert isinstance(result, Ambiguous)
    assert set(result.candidates) == {plain, paper}


def test_a_shortened_name_does_not_beat_another_materials_alias() -> None:
    clamshell, box = _placed("plastic clamshell container", "plastic to-go box")
    alias = MaterialAlias(box.id, "plastic clamshell")
    svc = _words_service(rows=[], materials=[clamshell, box], aliases=(alias,))

    result = svc.normalize("plastic clamshell", _PLACE)

    assert isinstance(result, Ambiguous)
    assert set(result.candidates) == {clamshell, box}


def test_a_container_word_that_adds_nothing_may_be_left_out() -> None:
    clamshell, togo = _placed(
        "plastic clamshell container", "plastic to-go container"
    )
    svc = _words_service(rows=[], materials=[clamshell, togo])

    assert svc.normalize("plastic clamshell", _PLACE) == Resolved(clamshell)
    assert isinstance(svc.normalize("plastic to-go", _PLACE), Uncertain)


def test_bubble_wrap_is_plastic_unless_the_words_say_otherwise() -> None:
    [wrap] = _placed("plastic bubble wrap")
    svc = _words_service(rows=[], materials=[wrap])

    assert svc.normalize("bubble wrap", _PLACE) == Resolved(wrap)
    asked = svc.normalize("what do I do with old bubble wrap", _PLACE)
    assert isinstance(asked, Resolved)
    assert svc.normalize("paper bubble wrap", _PLACE) == Uncertain(
        closest=(wrap,)
    )


@pytest.mark.parametrize(
    "query",
    [
        "padded envelope with bubble wrap",
        "paper mailer lined with bubble wrap",
        "vase wrapped in bubble wrap",
        "mailer made of bubble wrap",
        "envelope containing bubble wrap",
    ],
)
def test_an_item_made_with_bubble_wrap_is_not_bubble_wrap(query: str) -> None:
    [wrap] = _placed("plastic bubble wrap")
    svc = _words_service(rows=[], materials=[wrap])

    assert isinstance(svc.normalize(query, _PLACE), Uncertain)


@pytest.mark.parametrize(
    "query",
    [
        "newspaper can be recycled",
        "newspaper can I recycle it",
        "newspaper can go in the bin",
        "what do I do with newspaper",
    ],
)
def test_a_question_about_newspaper_names_no_other_item(query: str) -> None:
    newspaper = _mat(_MAT_A_ID, "newspaper")
    svc = _words_service(rows=[], materials=[newspaper])

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Resolved)
    assert result.material == newspaper


@pytest.mark.parametrize(
    "query", ["weed killer", "weed barrier fabric", "plastic weed"]
)
def test_an_item_only_partly_called_a_weed_is_no_weed(query: str) -> None:
    [weed] = _placed("weed")
    svc = _words_service(rows=[], materials=[weed])

    assert svc.normalize(query, _PLACE) == Uncertain(closest=(weed,))


@pytest.mark.parametrize(
    "query",
    ["weeds", "pulled weeds", "weeds from my yard", "can weeds go in compost"],
)
def test_weeds_are_weeds_however_they_are_asked_about(query: str) -> None:
    [weed] = _placed("weed")
    svc = _words_service(rows=[], materials=[weed])

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Resolved)
    assert result.material == weed


def test_a_substance_is_no_form() -> None:
    """ "Glasses" are worn; the material "glass" is not offered for them."""
    svc = _words_service(rows=[], materials=_placed("glass"))

    assert svc.normalize("glasses", _PLACE) == Uncertain(closest=())


def test_a_misspelled_substance_still_matches_by_similarity() -> None:
    [can] = _placed("aluminum can")
    svc = _words_service(rows=[(can.id, 0.8)], materials=[can])

    assert svc.normalize("alumnium can", _PLACE) == Resolved(material=can)


def test_on_a_place_only_materials_with_its_rules_are_matched() -> None:
    rules = MemRuleRepo()
    repo = MemMaterialRepo(rules)
    denver = make_jurisdiction()
    glass = _mat(_MAT_A_ID, "glass jar")
    plastic = _mat(_MAT_B_ID, "plastic jar")
    for material in (glass, plastic):
        repo.save(material)
        repo.save_alias(MaterialAlias(material.id, "jar"))
    rules.save(make_rule(jurisdiction_id=denver.id, material_id=glass.id))
    svc = MaterialNormalizerService(
        alias_search=MemMaterialAliasSearch([]), material_lookup=repo
    )

    result = svc.normalize("jar", denver.id)

    assert isinstance(result, Resolved)
    assert result.material == glass


def test_misspelling_returns_the_words_its_match_does_not_cover() -> None:
    can = _mat(_MAT_A_ID, "aluminum can")
    svc = _words_service(
        rows=[(_MAT_A_ID, 0.8)],
        materials=[can],
        aliases=(MaterialAlias(can.id, "soda tin"),),
    )

    result = svc.normalize("greasy tin alumnium cans", _PLACE)

    assert result == Resolved(material=can, leftover=("greasy", "tin"))


def test_misspelling_leftover_comes_from_the_best_matching_name() -> None:
    pizza = _mat(_MAT_A_ID, "pizza box")
    gift = MaterialAlias(pizza.id, "soiled gift box", analogy=True)
    svc = _words_service(
        rows=[(_MAT_A_ID, 0.72)], materials=[pizza], aliases=(gift,)
    )

    by_name = svc.normalize("soiled piza box", _PLACE)
    by_alias = svc.normalize("soiled gft box", _PLACE)

    assert by_name == Resolved(material=pizza, leftover=("soiled",))
    assert by_alias == Resolved(material=pizza, alias=gift, leftover=())


def test_vague_containment_carries_the_leftover() -> None:
    parent = _mat(_MAT_A_ID, "paper container")
    pizza = dataclasses.replace(
        _mat(_MAT_B_ID, "pizza box"), parent_id=parent.id
    )
    shipping = dataclasses.replace(
        _mat(_MAT_C_ID, "shipping box"), parent_id=parent.id
    )
    jar = _mat(MaterialId(uuid.uuid4()), "glass jar")
    tub = _mat(MaterialId(uuid.uuid4()), "plastic jar")
    svc = _words_service(
        rows=[],
        materials=[parent, pizza, shipping, jar, tub],
        aliases=(
            MaterialAlias(parent.id, "box"),
            MaterialAlias(jar.id, "jar"),
            MaterialAlias(tub.id, "jar"),
        ),
    )

    children = svc.normalize("greasy box", _PLACE)
    names = svc.normalize("wet jar lid", _PLACE)

    assert isinstance(children, Ambiguous)
    assert children.leftover == ("greasy",)
    assert isinstance(names, Ambiguous)
    assert names.leftover == ("wet", "lid")


def test_close_cluster_carries_the_words_no_candidate_covers() -> None:
    tub = _mat(_MAT_A_ID, "tub")
    tubs = _mat(_MAT_B_ID, "tubs")
    svc = _words_service(
        rows=[(_MAT_A_ID, 0.72), (_MAT_B_ID, 0.65)], materials=[tub, tubs]
    )

    result = svc.normalize("wet tubb", _PLACE)

    assert isinstance(result, Ambiguous)
    assert result.leftover == ("wet",)


def test_similar_text_that_spells_no_name_whole_is_a_miss() -> None:
    hdpe = _mat(_MAT_A_ID, "HDPE plastic bottle")
    svc = _words_service(
        rows=[(_MAT_A_ID, 0.75)],
        materials=[hdpe],
        aliases=(MaterialAlias(hdpe.id, "juice jug"),),
    )

    result = svc.normalize("juice carton", _PLACE)

    assert isinstance(result, Uncertain)
    assert result.closest == (hdpe,)


@pytest.mark.parametrize(
    "query",
    [
        "how do I throw batteries away",
        "batteries near me",
        "are batteries accepted",
        "how are batteries recycled",
        "battery disposal",
        "do batteries belong in compost",
    ],
)
def test_words_of_the_question_after_an_item_leave_it_that_item(
    query: str,
) -> None:
    [battery] = _placed("battery")
    svc = _words_service(rows=[], materials=[battery])

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Resolved)
    assert result.material == battery


@pytest.mark.parametrize(
    ("name", "query"),
    [
        ("plastic bottle", "plastic bottle opener"),
        ("steel can", "steel can opener"),
        ("paper towel", "paper towel holder"),
        ("glass jar", "glass jar lid"),
        ("pizza box", "Can I recycle a pizza box cutter?"),
        ("coffee grounds", "coffee grounds container"),
        ("light bulb", "light bulb box"),
        ("box", "box fan"),
        ("cardboard", "cardboard box cutter"),
        ("plastic bag", "plastic bag paper"),
        ("paint", "paint can"),
        ("paint", "can I recycle a paint can"),
        ("diaper", "diaper trash can"),
        ("paper", "paper clips"),
        ("glass", "glass cleaner"),
        ("brush", "old hair brush"),
        ("flower", "fake flowers"),
        ("brush", "hair brush"),
        ("brush", "wire brush"),
        ("stick", "usb stick"),
        ("stick", "hockey sticks"),
        ("sticks", "hockey stick"),
        ("branch", "bank branch"),
        ("stick", "stick of butter"),
    ],
)
def test_an_item_named_with_another_items_name_is_not_that_item(
    name: str, query: str
) -> None:
    [material] = _placed(name)
    svc = _words_service(rows=[], materials=[material])

    assert svc.normalize(query, _PLACE) == Uncertain(closest=(material,))


@pytest.mark.parametrize(
    "query", ["plastc botle opener", "is a plastc botle opener recyclable"]
)
def test_a_misspelled_item_named_with_another_items_name_is_not_that_item(
    query: str,
) -> None:
    [bottle] = _placed("plastic bottle")
    svc = _words_service(rows=[(bottle.id, 0.8)], materials=[bottle])

    assert svc.normalize(query, _PLACE) == Uncertain(closest=(bottle,))


@pytest.mark.parametrize(
    ("name", "query"),
    [
        ("plastic bottle", "plastic bottle #1"),
        ("aluminum can", "aluminum can metal"),
        ("pizza box", "pizza box but it has cheese on it"),
        ("plastic bottle", "plastic bottles, rinsed"),
        ("plastic bottle", "Is a plastic bottle recyclable in Denver?"),
        ("plastic bottle", "plastic bottle with a cap"),
        ("pizza box", "pizza box greasy"),
        ("steel can", "steel can can I recycle it"),
        ("cardboard", "cardboard box"),
        ("cardboard", "cardboard box from a move"),
        ("flower", "dead flowers"),
        ("brush", "brush"),
        ("brush", "yard brush"),
        ("brush", "where does brush go"),
        ("brush", "tree limbs and brush"),
        ("stick", "sticks"),
        ("stick", "a pile of sticks"),
        ("stick", "where do I put fallen sticks"),
        ("branch", "small tree branches"),
        ("branch", "pine branches"),
        ("sticks", "thick sticks"),
        ("paint", "paint can be recycled"),
        ("paint", "paint can I put it in the trash"),
        ("pizza box", "is a pizza box garbage"),
        ("light bulb", "do light bulbs need to be recycled"),
        ("light bulb", "light bulbs burned out"),
        ("paper", "paper receipts"),
    ],
)
def test_words_on_an_items_state_or_place_leave_it_that_item(
    name: str, query: str
) -> None:
    [material] = _placed(name)
    svc = _words_service(rows=[], materials=[material])

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Resolved)
    assert result.material == material


def test_a_word_inside_a_name_met_by_likeness_leaves_it_that_item() -> None:
    [bottle] = _placed("glass bottle")
    svc = _words_service(rows=[(bottle.id, 0.8)], materials=[bottle])

    assert svc.normalize("glass beer bottle", _PLACE) == Resolved(
        material=bottle, leftover=("beer",)
    )


@pytest.mark.parametrize(
    "query",
    [
        "coffee cup",
        "can I recycle coffee cups",
        "where do coffee cups go",
        "coffee cups can be recycled",
        "coffee cup empty",
        "coffee cup with lid",
        "to-go coffee cup",
        "to go coffee cup",
        "large hot coffee cup",
        "cardboard coffee cup",
        "are coffee cups compostable",
        "single-use coffee cup",
        "dirty starbucks coffee cup",
        "wet coffee cup",
        "paper coffee cup",
        "16 oz compostable paper coffee cup",
    ],
)
@pytest.mark.parametrize("name", ["paper coffee cup", "paper cup"])
def test_a_coffee_cup_is_the_paper_one(name: str, query: str) -> None:
    [cup] = _placed(name)
    svc = _words_service(
        rows=[],
        materials=[cup],
        aliases=(MaterialAlias(cup.id, "coffee cup"),),
    )

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Resolved)
    assert result.material == cup


@pytest.mark.parametrize(
    "query",
    [
        "ceramic coffee cup",
        "broken coffee cup",
        "reusable coffee cup",
        "travel coffee cup",
        "metal coffee cup",
        "plastic coffee cup",
        "coffee cup that is ceramic",
        "coffee cup of glass",
        "coffee cup from yeti",
        "coffee cup broken",
        "ceramic cofee cup",
        "coffee cup lid",
        "lid for coffee cup",
        "the lid on my coffee cup",
        "sleeve from coffee cup",
        "coffee cup holder",
        "compostable coffee cup",
        "reusable to-go coffee cup",
        "starbucks reusable coffee cup",
    ],
)
@pytest.mark.parametrize("name", ["paper coffee cup", "paper cup"])
def test_another_coffee_cup_is_not_the_paper_one(name: str, query: str) -> None:
    [cup] = _placed(name)
    svc = _words_service(
        rows=[(cup.id, 0.8)],
        materials=[cup],
        aliases=(
            MaterialAlias(cup.id, "coffee cup"),
            MaterialAlias(cup.id, "to-go coffee cup"),
            MaterialAlias(cup.id, "starbucks cup"),
        ),
    )

    assert isinstance(svc.normalize(query, _PLACE), Uncertain)


def test_a_coffee_cup_is_not_the_plastic_one() -> None:
    [cup] = _placed("plastic coffee cup")
    svc = _words_service(rows=[], materials=[cup])

    assert isinstance(svc.normalize("coffee cup", _PLACE), Uncertain)
    assert svc.normalize("plastic coffee cup", _PLACE) == Resolved(cup)


def test_a_weak_likeness_is_no_answer_beside_a_strong_one() -> None:
    cup, bread = _mat(_MAT_A_ID, "coffee cup"), _mat(_MAT_B_ID, "bagel")
    svc = _words_service(
        rows=[
            (_MAT_A_ID, TRIGRAM_SIMILARITY_THRESHOLD),
            (_MAT_B_ID, TRIGRAM_SIMILARITY_THRESHOLD - 0.1),
        ],
        materials=[cup, bread],
    )

    assert svc.normalize("coffee bag", _PLACE) == Uncertain(
        closest=(cup, bread)
    )


def test_a_weak_likeness_that_takes_every_word_is_the_answer() -> None:
    can, foil = _placed("aluminum can", "aluminum foil")
    svc = _words_service(
        rows=[
            (can.id, TRIGRAM_SIMILARITY_THRESHOLD),
            (foil.id, TRIGRAM_SIMILARITY_THRESHOLD - 0.1),
        ],
        materials=[can, foil],
    )

    assert svc.normalize("aluminum fol", _PLACE) == Resolved(foil)


def test_a_strong_likeness_beats_a_weak_one_that_leaves_words() -> None:
    can, alone = _mat(_MAT_A_ID, "aluminum can"), _mat(_MAT_B_ID, "cann")
    svc = _words_service(
        rows=[
            (_MAT_A_ID, TRIGRAM_SIMILARITY_THRESHOLD),
            (_MAT_B_ID, TRIGRAM_SIMILARITY_THRESHOLD - 0.1),
        ],
        materials=[can, alone],
    )

    assert svc.normalize("alumnium canm", _PLACE) == Resolved(can)


@pytest.mark.parametrize("query", ["straw", "old straws"])
def test_a_bare_straw_is_never_one_kind(query: str) -> None:
    svc = _words_service(rows=[], materials=_placed(*_HOUSEHOLD))

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Ambiguous)
    assert {m.canonical_name for m in result.candidates} == {
        "plastic straw",
        "metal straw",
    }


def test_a_plural_can_is_an_item_wherever_it_stands() -> None:
    svc = _words_service(
        rows=[], materials=_placed("aluminum can", "steel can")
    )

    assert isinstance(svc.normalize("are cans recyclable", _PLACE), Ambiguous)


@pytest.mark.parametrize("query", ["cup", "cups", "can I recycle a cup"])
def test_a_bare_sort_of_item_offers_its_kinds(query: str) -> None:
    plastic, coffee, jar = _placed(
        "plastic cup", "paper coffee cup", "glass jar"
    )
    svc = _words_service(rows=[], materials=[coffee, jar, plastic])

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Ambiguous)
    assert result.candidates == (plastic, coffee)


def test_a_bare_sort_known_in_one_substance_offers_nothing() -> None:
    svc = _words_service(
        rows=[], materials=_placed("aluminum pie tray", "aluminum foil tray")
    )

    assert isinstance(svc.normalize("tray", _PLACE), Uncertain)


@pytest.mark.parametrize(
    "query",
    [
        "world cup",
        "plastic can",
        "compostable cup",
        "can i recycle this",
        "what can i recycle",
        "trash can",
        "can this go in the garbage can",
        "compost cups",
    ],
)
def test_a_sort_of_item_not_said_alone_offers_nothing(query: str) -> None:
    svc = _words_service(
        rows=[],
        materials=_placed(
            "plastic cup", "paper coffee cup", "aluminum can", "steel can"
        ),
    )

    assert isinstance(svc.normalize(query, _PLACE), Uncertain)


@pytest.mark.parametrize(
    ("query", "name"),
    [
        ("paper towls", "paper towel"),
        ("coffe cup", "paper coffee cup"),
        ("can i recycle paper towls", "paper towel"),
    ],
)
def test_a_dropped_letter_still_finds_the_longer_name(
    query: str, name: str
) -> None:
    materials = _placed("paper", "paper towel", "paper coffee cup")
    svc = _words_service(rows=[], materials=materials)

    result = svc.normalize(query, _PLACE)

    assert isinstance(result, Resolved)
    assert result.material.canonical_name == name


@pytest.mark.parametrize(
    "query", ["plastic tube", "metal cane", "meal can", "candy rapper"]
)
def test_another_word_is_not_a_misspelling(query: str) -> None:
    svc = _words_service(
        rows=[],
        materials=_placed("plastic tub", "metal can", "candy wrapper"),
    )

    assert not isinstance(svc.normalize(query, _PLACE), Resolved)


def test_a_word_the_place_knows_is_not_respelled() -> None:
    svc = _words_service(
        rows=[], materials=_placed("plastic tablet case", "wooden table")
    )

    result = svc.normalize("plastic table case", _PLACE)

    assert not isinstance(result, Resolved)
