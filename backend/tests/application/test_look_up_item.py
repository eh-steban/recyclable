"""LookUpItem: an item in Denver, answered from approved rules alone."""

import dataclasses
import uuid
from datetime import UTC, date, datetime
from typing import override

import pytest

from src.application.look_up_item import LookUpItem
from src.domain.ingestion.proposals import IngestionBatch, RunState
from src.domain.knowledge_base.catch_all import CatchAllLine
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionType,
)
from src.domain.knowledge_base.material import Material, MaterialAlias
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Disposition,
    Rule,
    RuleId,
)
from src.domain.knowledge_base.source import SourceDocument
from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layered_answer import (
    AnswerStatus,
    Layer,
    LayeredAnswer,
    Note,
    NoteCode,
)
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_material,
    make_rule,
    make_source_document,
)
from tests.utils.fakes.catch_all_repo import MemCatchAllRepo
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.source_repo import MemSourceRepo

TODAY = date(2026, 12, 14)


@dataclasses.dataclass
class _World:
    places: MemJurisdictionRepo
    materials: MemMaterialRepo
    rules: MemRuleRepo
    sources: MemSourceRepo
    catch_alls: MemCatchAllRepo
    denver: Jurisdiction
    colorado: Jurisdiction
    denver_page: SourceDocument
    state_list: SourceDocument

    def look_up(self) -> LookUpItem:
        return LookUpItem(
            jurisdiction_repo=self.places,
            material_repo=self.materials,
            rule_repo=self.rules,
            source_repo=self.sources,
            catch_all_repo=self.catch_alls,
            today=lambda: TODAY,
        )

    def material(self, slug: str, name: str, *aliases: str) -> Material:
        material = make_material(slug=slug, canonical_name=name)
        self.materials.save(material)
        for alias in aliases:
            self.materials.save_alias(MaterialAlias(material.id, alias))
        return material

    def denver_rule(
        self,
        material: Material,
        status: AcceptedStatus,
        quote: str,
        disposition: Disposition = Disposition.CURBSIDE_RECYCLE,
    ) -> Rule:
        rule = make_rule(
            jurisdiction_id=self.denver.id,
            material_id=material.id,
            source_document_id=self.denver_page.id,
            accepted_status=status,
            disposition=disposition,
            source_quote=quote,
        )
        self.rules.save(rule)
        return rule

    def state_rule(
        self, material: Material, status: AcceptedStatus, quote: str
    ) -> Rule:
        rule = make_rule(
            jurisdiction_id=self.colorado.id,
            material_id=material.id,
            source_document_id=self.state_list.id,
            accepted_status=status,
            source_quote=quote,
        )
        self.rules.save(rule)
        return rule


def _world(
    places: MemJurisdictionRepo | None = None,
    materials: MemMaterialRepo | None = None,
    rules: MemRuleRepo | None = None,
    sources: MemSourceRepo | None = None,
    catch_alls: MemCatchAllRepo | None = None,
) -> _World:
    places = places or MemJurisdictionRepo()
    sources = sources or MemSourceRepo()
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
        places.save(place)
    for source in (denver_page, state_list):
        sources.save(source)
    return _World(
        places=places,
        materials=materials or MemMaterialRepo(),
        rules=rules or MemRuleRepo(),
        sources=sources,
        catch_alls=catch_alls or MemCatchAllRepo(),
        denver=denver,
        colorado=colorado,
        denver_page=denver_page,
        state_list=state_list,
    )


def _answer(result: LayeredAnswer | NoEvaluation) -> LayeredAnswer:
    assert isinstance(result, LayeredAnswer), result
    return result


def test_item_no_layer_covers_is_refused() -> None:
    world = _world()
    _ = world.material("aluminum-can", "aluminum can")

    result = world.look_up().execute("aluminum can", "Denver")

    assert result == NoEvaluation(reason=NoEvaluationReason.NO_EVIDENCE)


def test_replaced_rule_never_appears() -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    old = world.denver_rule(can, AcceptedStatus.REJECTED, "Cans: no")
    new = make_rule(
        jurisdiction_id=world.denver.id,
        material_id=can.id,
        source_document_id=world.denver_page.id,
        source_quote="Aluminum cans",
    )
    world.rules.replace(old.id, new)

    answer = _answer(world.look_up().execute("aluminum can", "Denver"))

    assert [s.quote for s in answer.layers] == ["Aluminum cans"]


def test_sibling_place_rule_never_appears() -> None:
    world = _world()
    boulder = make_jurisdiction(
        slug="boulder-co-us", name="Boulder", parent_id=world.colorado.id
    )
    world.places.save(boulder)
    can = world.material("aluminum-can", "aluminum can")
    world.rules.save(
        make_rule(
            jurisdiction_id=boulder.id,
            material_id=can.id,
            source_quote="Boulder takes cans",
        )
    )

    result = world.look_up().execute("aluminum can", "Denver")

    assert result == NoEvaluation(reason=NoEvaluationReason.NO_EVIDENCE)


def test_state_layer_matches_category_by_its_example_alias() -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    metal = world.material("metal-containers", "Metal cans", "aluminum can")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Aluminum cans")
    _ = world.state_rule(metal, AcceptedStatus.ACCEPTED, "Metal cans")

    answer = _answer(world.look_up().execute("Aluminum Can", "Denver"))

    assert answer.deciding_layer is Layer.LOCAL
    assert [
        (s.layer, s.material.slug if s.material else None)
        for s in answer.layers
    ] == [
        (Layer.LOCAL, "aluminum-can"),
        (Layer.STATE, "metal-containers"),
    ]


def test_item_only_the_state_matches_is_not_confirmed() -> None:
    world = _world()
    tub = world.material("pp-rigid", "Polypropylene rigid", "yogurt tub")
    other = world.material("steel-can", "steel can")
    _ = world.denver_rule(other, AcceptedStatus.ACCEPTED, "Steel cans")
    _ = world.state_rule(tub, AcceptedStatus.ACCEPTED, "PP rigid packaging")

    answer = _answer(world.look_up().execute("yogurt tub", "Denver"))

    assert answer.status is AnswerStatus.NOT_CONFIRMED
    assert answer.deciding_layer is None
    assert any(n.url == "https://denvergov.org/311" for n in answer.notes)


def test_catch_all_line_travels_on_a_not_confirmed_answer() -> None:
    world = _world()
    tub = world.material("pp-rigid", "Polypropylene rigid", "yogurt tub")
    other = world.material("steel-can", "steel can")
    _ = world.denver_rule(other, AcceptedStatus.ACCEPTED, "Steel cans")
    _ = world.state_rule(tub, AcceptedStatus.ACCEPTED, "PP rigid packaging")
    world.catch_alls.save(
        CatchAllLine(
            id=uuid.uuid4(),
            source_document_id=world.denver_page.id,
            quote="Anything not listed goes in the trash.",
            batch_id=uuid.uuid4(),
        )
    )

    answer = _answer(world.look_up().execute("yogurt tub", "Denver"))

    catch_all = answer.layers[0]
    assert catch_all.catch_all is True
    assert catch_all.quote == "Anything not listed goes in the trash."
    assert catch_all.source is not None
    assert catch_all.source.url == "https://denvergov.org/recycle"


def test_unknown_status_denver_rule_covers_no_layer() -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.denver_rule(
        can, AcceptedStatus.UNKNOWN, "Aluminum cans", Disposition.UNKNOWN
    )
    _ = world.state_rule(can, AcceptedStatus.ACCEPTED, "Metal cans")

    answer = _answer(world.look_up().execute("aluminum can", "Denver"))

    assert answer.status is AnswerStatus.NOT_CONFIRMED
    assert [s.layer for s in answer.layers] == [Layer.STATE]
    assert Note(NoteCode.CITY_HELP, url="https://denvergov.org/311") in (
        answer.notes
    )


def test_only_unknown_status_rules_are_refused_as_status_not_stated() -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.denver_rule(
        can, AcceptedStatus.UNKNOWN, "Aluminum cans", Disposition.UNKNOWN
    )
    _ = world.state_rule(can, AcceptedStatus.UNKNOWN, "Metal cans")

    result = world.look_up().execute("aluminum can", "Denver")

    assert result == NoEvaluation(reason=NoEvaluationReason.STATUS_NOT_STATED)


def test_city_option_item_with_no_catch_all_is_refused_as_incomplete() -> None:
    world = _world()
    film = world.material("plastic-film", "plastic film")
    other = world.material("steel-can", "steel can")
    _ = world.denver_rule(other, AcceptedStatus.ACCEPTED, "Steel cans")
    _ = world.state_rule(film, AcceptedStatus.CONDITIONAL, "Plastic film")

    result = world.look_up().execute("plastic film", "Denver")

    assert result == NoEvaluation(reason=NoEvaluationReason.INCOMPLETE_ANSWER)


def test_text_matching_two_materials_on_one_layer_is_ambiguous() -> None:
    world = _world()
    glass = world.material("glass-jar", "glass jar", "jar")
    plastic = world.material("plastic-jar", "plastic jar", "jar")
    _ = world.denver_rule(glass, AcceptedStatus.ACCEPTED, "Glass jars")
    _ = world.denver_rule(plastic, AcceptedStatus.ACCEPTED, "Plastic jars")

    result = world.look_up().execute("jar", "Denver")

    assert result == NoEvaluation(reason=NoEvaluationReason.AMBIGUOUS_MATERIAL)


def test_parent_material_is_ambiguous() -> None:
    world = _world()
    box = world.material("box", "box")
    world.materials.save(make_material(slug="pizza-box", parent_id=box.id))
    _ = world.denver_rule(box, AcceptedStatus.ACCEPTED, "Boxes")

    result = world.look_up().execute("box", "Denver")

    assert result == NoEvaluation(reason=NoEvaluationReason.AMBIGUOUS_MATERIAL)


def test_item_named_only_under_a_qualifier_is_never_rejected() -> None:
    world = _world()
    paint = world.material("paint", "paint")
    steel = world.material("steel-can", "steel can")
    _ = world.denver_rule(steel, AcceptedStatus.ACCEPTED, "Steel cans")
    world.rules.save(
        make_rule(
            jurisdiction_id=world.denver.id,
            material_id=paint.id,
            source_document_id=world.denver_page.id,
            disposition=Disposition.DROPOFF,
            qualifier="up to 5 gallons",
            source_quote="Paint up to 5 gallons: take to drop-off",
        )
    )
    _ = world.state_rule(paint, AcceptedStatus.CONDITIONAL, "Paint")
    world.catch_alls.save(
        CatchAllLine(
            id=uuid.uuid4(),
            source_document_id=world.denver_page.id,
            quote="Anything not listed goes in the trash.",
            batch_id=uuid.uuid4(),
        )
    )

    result = world.look_up().execute("paint", "Denver")

    assert result == NoEvaluation(reason=NoEvaluationReason.AMBIGUOUS_MATERIAL)


def test_answers_with_no_model_and_worker_down() -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Aluminum cans")
    ingestion = MemIngestionRepo()
    waiting = IngestionBatch.start_from_source(
        id=ingestion.next_batch_id(),
        registered_source_id=ingestion.next_registered_source_id(),
        model_id="claude-sonnet",
        prompt_version="extract_rules_v2",
        started_at=datetime(2026, 12, 14, tzinfo=UTC),
    ).wait()
    ingestion.save_batch(waiting)

    answer = _answer(world.look_up().execute("aluminum can", "Denver"))

    assert waiting.run_state is RunState.WAITING
    assert answer.status is AnswerStatus.ACCEPTED
    assert [s.quote for s in answer.layers] == ["Aluminum cans"]


@pytest.mark.parametrize(
    "location",
    ["Boulder", "Austin, TX", "", "80012", "80014", "80022", "80033", "80123"],
)
def test_location_outside_denver_is_refused(location: str) -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Aluminum cans")

    result = world.look_up().execute("aluminum can", location)

    assert result == NoEvaluation(reason=NoEvaluationReason.OUT_OF_JURISDICTION)


class _Sealed:
    """Writes are refused once `sealed` is set, after the test's setup."""

    sealed: bool = False

    def _write(self) -> None:
        if self.sealed:
            raise AssertionError(f"the lookup wrote to {type(self).__name__}")


class _Places(_Sealed, MemJurisdictionRepo):
    @override
    def save(self, entity: Jurisdiction, /) -> None:
        self._write()
        super().save(entity)


class _Materials(_Sealed, MemMaterialRepo):
    @override
    def save(self, entity: Material, /) -> None:
        self._write()
        super().save(entity)

    @override
    def save_alias(self, alias: MaterialAlias) -> None:
        self._write()
        super().save_alias(alias)


class _Rules(_Sealed, MemRuleRepo):
    @override
    def save(self, entity: Rule, /) -> None:
        self._write()
        super().save(entity)

    @override
    def replace(self, old_id: RuleId, new_rule: Rule) -> None:
        self._write()
        super().replace(old_id, new_rule)

    @override
    def retire(self, rule_id: RuleId, at: datetime) -> None:
        self._write()
        super().retire(rule_id, at)


class _Sources(_Sealed, MemSourceRepo):
    @override
    def save(self, entity: SourceDocument, /) -> None:
        self._write()
        super().save(entity)


class _CatchAlls(_Sealed, MemCatchAllRepo):
    @override
    def save(self, line: CatchAllLine, /) -> None:
        self._write()
        super().save(line)


def test_lookup_calls_no_repo_write() -> None:
    repos = (_Places(), _Materials(), _Rules(), _Sources(), _CatchAlls())
    world = _world(*repos)
    can = world.material("aluminum-can", "aluminum can")
    metal = world.material("metal-containers", "Metal cans", "aluminum can")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Aluminum cans")
    _ = world.state_rule(metal, AcceptedStatus.ACCEPTED, "Metal cans")
    for repo in repos:
        repo.sealed = True

    answer = _answer(world.look_up().execute("aluminum can", "Denver"))

    assert answer.status is AnswerStatus.ACCEPTED
