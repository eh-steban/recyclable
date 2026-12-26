"""A small in-memory knowledge base -- Colorado and Denver -- served by
the app's lookup and its pages."""

import dataclasses
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime

from src.application.answer_cache import AnswerCache
from src.application.get_jurisdiction_page import GetJurisdictionPage
from src.application.get_material_page import GetMaterialPage
from src.application.look_up_item import LookUpItem
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionType,
)
from src.domain.knowledge_base.material import Material, MaterialAlias
from src.domain.knowledge_base.material_normalizer import (
    MaterialNormalizerService,
)
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition, Rule
from src.domain.knowledge_base.source import SourceDocument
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


@dataclasses.dataclass
class LookupWorld:
    places: MemJurisdictionRepo
    materials: MemMaterialRepo
    rules: MemRuleRepo
    sources: MemSourceRepo
    catch_alls: MemCatchAllRepo
    colorado: Jurisdiction
    denver: Jurisdiction
    denver_page: SourceDocument
    state_list: SourceDocument

    @contextmanager
    def look_up(self, cache: AnswerCache) -> Generator[LookUpItem]:
        """`create_app`'s `look_up`: a lookup over this world."""
        yield LookUpItem(
            us_places=UsPlaces({}),
            jurisdiction_repo=self.places,
            rule_repo=self.rules,
            source_repo=self.sources,
            catch_all_repo=self.catch_alls,
            place_directory=make_place_directory(),
            material_normalizer=self._normalizer(),
            today=lambda: TODAY,
            answer_cache=cache,
            unserved_log=MemUnservedRequestLog(),
            now=lambda: datetime(2026, 12, 14, 9, 30, tzinfo=UTC),
        )

    def material_page(self, today: date = TODAY) -> GetMaterialPage:
        return GetMaterialPage(
            jurisdiction_repo=self.places,
            material_repo=self.materials,
            rule_repo=self.rules,
            source_repo=self.sources,
            catch_all_repo=self.catch_alls,
            material_normalizer=self._normalizer(),
            today=lambda: today,
        )

    def jurisdiction_page(self, today: date = TODAY) -> GetJurisdictionPage:
        return GetJurisdictionPage(
            jurisdiction_repo=self.places,
            material_repo=self.materials,
            rule_repo=self.rules,
            source_repo=self.sources,
            catch_all_repo=self.catch_alls,
            material_normalizer=self._normalizer(),
            today=lambda: today,
        )

    def _normalizer(self) -> MaterialNormalizerService:
        return MaterialNormalizerService(
            alias_search=MemMaterialAliasSearch([]),
            material_lookup=self.materials,
        )

    def material(self, slug: str, name: str, *aliases: str) -> Material:
        material = make_material(slug=slug, canonical_name=name)
        self.materials.save(material)
        for alias in aliases:
            self.materials.save_alias(MaterialAlias(material.id, alias))
        return material

    def rule(
        self,
        page: SourceDocument,
        material: Material,
        status: AcceptedStatus,
        quote: str,
        disposition: Disposition = Disposition.CURBSIDE_RECYCLE,
        preparation_steps: tuple[str, ...] = (),
    ) -> Rule:
        rule = make_rule(
            jurisdiction_id=page.jurisdiction_id,
            material_id=material.id,
            source_document_id=page.id,
            accepted_status=status,
            disposition=disposition,
            source_quote=quote,
            preparation_steps=preparation_steps,
        )
        self.rules.save(rule)
        return rule


def make_lookup_world() -> LookupWorld:
    """Colorado and Denver, each with one source page, and no rules."""
    colorado = make_jurisdiction(
        slug="colorado-us",
        name="Colorado",
        type=JurisdictionType.STATE,
        help_url="https://cdphe.colorado.gov/recycling",
    )
    denver = make_jurisdiction(
        slug="denver-co-us", name="Denver", parent_id=colorado.id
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
    places, sources = MemJurisdictionRepo(), MemSourceRepo()
    rules = MemRuleRepo()
    for place in (colorado, denver):
        places.save(place)
    for page in (denver_page, state_list):
        sources.save(page)
    return LookupWorld(
        places=places,
        materials=MemMaterialRepo(rules),
        rules=rules,
        sources=sources,
        catch_alls=MemCatchAllRepo(),
        colorado=colorado,
        denver=denver,
        denver_page=denver_page,
        state_list=state_list,
    )


def make_stocked_lookup_world() -> LookupWorld:
    """Some of the gold set's items, ruled on both layers: answers with
    steps to do and not to do, a rejection, a vague item, and misses."""
    world = make_lookup_world()
    pizza = world.material("pizza-box", "pizza box")
    jar = world.material("glass-jar", "glass jar", "glass bottle")
    can = world.material("aluminum-can", "aluminum can", "soup can")
    bag = world.material("plastic-bag", "plastic grocery bag")
    paper = world.material("newspaper", "newspaper")
    _ = world.rule(
        world.denver_page,
        pizza,
        AcceptedStatus.CONDITIONAL,
        "Pizza boxes: no food or grease",
        preparation_steps=("Remove food", "Do not bag"),
    )
    _ = world.rule(
        world.state_list, pizza, AcceptedStatus.ACCEPTED, "Corrugated boxes"
    )
    for material, quote in ((jar, "Glass jars"), (can, "Aluminum cans")):
        _ = world.rule(
            world.denver_page, material, AcceptedStatus.ACCEPTED, quote
        )
        _ = world.rule(
            world.state_list, material, AcceptedStatus.ACCEPTED, quote
        )
    _ = world.rule(
        world.denver_page,
        bag,
        AcceptedStatus.REJECTED,
        "No plastic bags",
        disposition=Disposition.LANDFILL,
    )
    _ = world.rule(
        world.state_list, paper, AcceptedStatus.ACCEPTED, "Newspaper"
    )
    cereal = world.material("cereal-box", "cereal box")
    _ = world.rule(
        world.denver_page, cereal, AcceptedStatus.ACCEPTED, "Cereal boxes"
    )
    for material in (pizza, cereal):
        world.materials.save_alias(MaterialAlias(material.id, "box"))
    return world
