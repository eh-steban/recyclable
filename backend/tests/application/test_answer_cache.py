"""A repeat lookup is served from the answer cache, and matches a fresh
answer: a change to anything an answer reads, or crossing the phase-in,
drops the cached answer (TR-20, D26, INV-AUTH-002)."""

import dataclasses
from datetime import UTC, date, datetime, timedelta
from typing import override

from src.application.answer_cache import AnswerCache
from src.application.look_up_item import LookUpItem
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionType,
)
from src.domain.knowledge_base.material import Material, MaterialAlias
from src.domain.knowledge_base.material_normalizer import (
    MaterialNormalizerService,
)
from src.domain.knowledge_base.rule import AcceptedStatus, Rule
from src.domain.knowledge_base.source import SourceDocument
from src.domain.retrieval.layer_selection import STATE_LIST_REQUIRED_FROM
from src.domain.retrieval.layered_answer import (
    AnswerStatus,
    DateLabel,
    ItemLookup,
    Layer,
    LayeredAnswer,
    NoteCode,
)
from src.domain.retrieval.us_places import UsPlaces
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_material,
    make_rule,
    make_source_document,
)
from tests.utils.builders.places import make_place_directory
from tests.utils.fakes.catch_all_repo import MemCatchAllRepo
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.material_alias_search import MemMaterialAliasSearch
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.source_repo import MemSourceRepo
from tests.utils.fakes.unserved_request_log import MemUnservedRequestLog

TODAY = date(2026, 12, 14)
_SLUGS = ("colorado-us", "denver-co-us")


class _Store(MemRuleRepo):
    """The rules, with the other stored records an answer reads, all in
    the fingerprint, as the real repo's covers them."""

    def __init__(self) -> None:
        super().__init__()
        self.places: MemJurisdictionRepo = MemJurisdictionRepo()
        self.materials: MemMaterialRepo = MemMaterialRepo(self)
        self.sources: MemSourceRepo = MemSourceRepo()
        self.catch_alls: MemCatchAllRepo = MemCatchAllRepo()

    @override
    def current_fingerprint(self) -> str:
        places = [
            p for p in map(self.places.find_by_slug, _SLUGS) if p is not None
        ]
        materials = sorted(self.materials.all_materials(), key=repr)
        return repr(
            (
                super().current_fingerprint(),
                materials,
                [self.materials.find_aliases_for(m.id) for m in materials],
                places,
                [self.sources.find_for_jurisdiction(p.id) for p in places],
                self.catch_alls.find_all(),
            )
        )


@dataclasses.dataclass
class _World:
    store: _Store
    denver: Jurisdiction
    colorado: Jurisdiction
    denver_page: SourceDocument
    state_list: SourceDocument
    cache: AnswerCache = dataclasses.field(default_factory=AnswerCache)

    def look_up(
        self, cache: AnswerCache | None = None, today: date = TODAY
    ) -> LookUpItem:
        return LookUpItem(
            us_places=UsPlaces({}),
            jurisdiction_repo=self.store.places,
            rule_repo=self.store,
            source_repo=self.store.sources,
            catch_all_repo=self.store.catch_alls,
            place_directory=make_place_directory(),
            material_normalizer=MaterialNormalizerService(
                alias_search=MemMaterialAliasSearch([]),
                material_lookup=self.store.materials,
            ),
            today=lambda: today,
            answer_cache=self.cache if cache is None else cache,
            unserved_log=MemUnservedRequestLog(),
            now=lambda: datetime(2026, 12, 14, 9, 30, tzinfo=UTC),
        )

    def fresh(self, item: str, location: str) -> ItemLookup:
        return self.look_up(AnswerCache()).execute(item, location)

    def material(self, slug: str, name: str, *aliases: str) -> Material:
        material = make_material(slug=slug, canonical_name=name)
        self.store.materials.save(material)
        for alias in aliases:
            self.store.materials.save_alias(MaterialAlias(material.id, alias))
        return material

    def rule(
        self,
        material: Material,
        quote: str,
        place: Jurisdiction | None = None,
        status: AcceptedStatus = AcceptedStatus.ACCEPTED,
    ) -> Rule:
        on = place or self.denver
        rule = make_rule(
            jurisdiction_id=on.id,
            material_id=material.id,
            source_document_id=(
                self.denver_page if on is self.denver else self.state_list
            ).id,
            accepted_status=status,
            source_quote=quote,
        )
        self.store.save(rule)
        return rule


def _world() -> _World:
    store = _Store()
    colorado = make_jurisdiction(
        slug="colorado-us",
        name="Colorado",
        type=JurisdictionType.STATE,
        help_url="https://cdphe.colorado.gov/recycling",
    )
    denver = make_jurisdiction(
        slug="denver-co-us",
        name="Denver",
        parent_id=colorado.id,
        help_url="https://denvergov.org/311",
    )
    denver_page = make_source_document(
        jurisdiction_id=denver.id,
        url="https://denvergov.org/recycle",
        title="Denver Recycles",
        fetched_at=datetime(2026, 11, 2, tzinfo=UTC),
    )
    state_list = make_source_document(
        jurisdiction_id=colorado.id,
        url="https://cdphe.colorado.gov/list",
        title="Statewide Recyclable Materials List",
        fetched_at=datetime(2026, 10, 1, tzinfo=UTC),
    )
    for place in (colorado, denver):
        store.places.save(place)
    for source in (denver_page, state_list):
        store.sources.save(source)
    return _World(store, denver, colorado, denver_page, state_list)


def _answer(result: ItemLookup) -> LayeredAnswer:
    assert isinstance(result.outcome, LayeredAnswer), result
    return result.outcome


def _can_world() -> tuple[_World, Material, Rule]:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    metal = world.material("metal-cans", "Metal cans", "aluminum can")
    rule = world.rule(can, "Aluminum cans")
    _ = world.rule(metal, "Metal cans", world.colorado)
    return world, can, rule


def _tub_world() -> _World:
    """An item only the state names, in Denver: not confirmed."""
    world = _world()
    tub = world.material("pp-rigid", "Polypropylene rigid", "yogurt tub")
    _ = world.rule(world.material("steel-can", "steel can"), "Steel cans")
    _ = world.rule(tub, "PP rigid packaging", world.colorado)
    return world


def test_repeat_request_matches_fresh_answer() -> None:
    world, _, _ = _can_world()
    first = world.look_up().execute("aluminum can", "Denver")

    repeat = world.look_up().execute("  Aluminum  CAN ", "denver")

    assert repeat == world.fresh("  Aluminum  CAN ", "denver")
    assert repeat.reading.item == "  Aluminum  CAN "
    assert repeat.outcome == first.outcome


def test_replaced_rule_drops_cached_answer() -> None:
    world, can, old = _can_world()
    _ = world.look_up().execute("aluminum can", "Denver")
    new = make_rule(
        jurisdiction_id=world.denver.id,
        material_id=can.id,
        source_document_id=world.denver_page.id,
        accepted_status=AcceptedStatus.REJECTED,
        source_quote="Cans go in the trash",
    )
    world.store.replace(old.id, new)

    answer = _answer(world.look_up().execute("aluminum can", "Denver"))

    assert answer.status is AnswerStatus.REJECTED
    assert answer.layers[0].quote == "Cans go in the trash"
    assert answer == _answer(world.fresh("aluminum can", "Denver"))


def test_changed_help_link_drops_cached_answer() -> None:
    world = _tub_world()
    before = _answer(world.look_up().execute("yogurt tub", "Denver"))
    assert before.status is AnswerStatus.NOT_CONFIRMED
    world.store.places.save(
        dataclasses.replace(world.denver, help_url="https://denver.gov/help")
    )

    answer = _answer(world.look_up().execute("yogurt tub", "Denver"))

    assert [n.url for n in answer.notes if n.code is NoteCode.CITY_HELP] == [
        "https://denver.gov/help"
    ]


def test_refetched_source_drops_cached_answer() -> None:
    world, _, _ = _can_world()
    _ = world.look_up().execute("aluminum can", "Denver")
    world.store.sources.save(
        dataclasses.replace(
            world.denver_page, fetched_at=datetime(2026, 12, 13, tzinfo=UTC)
        )
    )

    answer = _answer(world.look_up().execute("aluminum can", "Denver"))

    local = answer.layers[0]
    assert local.layer is Layer.LOCAL
    assert (local.date_label, local.date) == (
        DateLabel.VERIFIED_ON,
        date(2026, 12, 13),
    )


def test_renamed_material_drops_cached_answer() -> None:
    world, can, _ = _can_world()
    _ = world.look_up().execute("aluminum can", "Denver")
    world.store.materials.save(
        dataclasses.replace(can, canonical_name="aluminum beverage can")
    )
    world.store.materials.save_alias(MaterialAlias(can.id, "aluminum can"))

    answer = _answer(world.look_up().execute("aluminum can", "Denver"))

    local = answer.layers[0]
    assert local.material is not None
    assert local.material.name == "aluminum beverage can"


def test_crossing_the_phase_in_drops_cached_answer() -> None:
    world = _world()
    tub = world.material("pp-rigid", "Polypropylene rigid", "yogurt tub")
    _ = world.rule(tub, "PP rigid packaging", world.colorado)
    eve = STATE_LIST_REQUIRED_FROM - timedelta(days=1)
    before = _answer(world.look_up(today=eve).execute("yogurt tub", "Boulder"))
    assert before.status is AnswerStatus.NOT_CONFIRMED

    answer = _answer(
        world.look_up(today=STATE_LIST_REQUIRED_FROM).execute(
            "yogurt tub", "Boulder"
        )
    )

    assert answer.status is AnswerStatus.ACCEPTED
    assert answer.deciding_layer is Layer.STATE
