"""LookUpItem: an item in Denver, in the user's own words, answered from
approved rules alone."""

import dataclasses
import uuid
from datetime import UTC, date, datetime
from typing import override

import pytest

from src.application.answer_cache import AnswerCache
from src.application.look_up_item import LookUpItem
from src.domain.ingestion.proposals import IngestionBatch, RunState
from src.domain.knowledge_base.catch_all import CatchAllLine
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionId,
    JurisdictionType,
)
from src.domain.knowledge_base.material import (
    Material,
    MaterialAlias,
    MaterialId,
)
from src.domain.knowledge_base.material_normalizer import (
    AMBIGUOUS_CAP,
    MaterialNormalizerService,
)
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Disposition,
    Rule,
    RuleId,
    StepSource,
)
from src.domain.knowledge_base.source import SourceDocument
from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layer_selection import STATE_LIST_REQUIRED_FROM
from src.domain.retrieval.layered_answer import (
    Action,
    AnswerStatus,
    Candidates,
    ItemLookup,
    Layer,
    LayeredAnswer,
    LayerReading,
    MaterialRef,
    Note,
    NoteCode,
    PlaceCandidates,
    PlaceRef,
    SourceRef,
    StepCitation,
)
from src.domain.retrieval.unserved_request import (
    UnservedReason,
    UnservedRequest,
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
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.material_alias_search import MemMaterialAliasSearch
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.source_repo import MemSourceRepo
from tests.utils.fakes.unserved_request_log import MemUnservedRequestLog

TODAY = date(2026, 12, 14)
NOW = datetime(2026, 12, 14, 9, 30, tzinfo=UTC)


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
    # What the trigram search scores on each place, most similar first.
    similar: dict[JurisdictionId, list[tuple[MaterialId, float]]] = (
        dataclasses.field(default_factory=dict)
    )
    unserved: MemUnservedRequestLog = dataclasses.field(
        default_factory=MemUnservedRequestLog
    )

    def look_up(self, today: date = TODAY) -> LookUpItem:
        return LookUpItem(
            us_places=UsPlaces({}),
            jurisdiction_repo=self.places,
            rule_repo=self.rules,
            source_repo=self.sources,
            catch_all_repo=self.catch_alls,
            place_directory=make_place_directory(),
            material_normalizer=MaterialNormalizerService(
                alias_search=MemMaterialAliasSearch([], self.similar),
                material_lookup=self.materials,
            ),
            today=lambda: today,
            answer_cache=AnswerCache(),
            unserved_log=self.unserved,
            now=lambda: NOW,
        )

    def material(
        self,
        slug: str,
        name: str,
        *aliases: str,
        parent: Material | None = None,
    ) -> Material:
        material = make_material(
            slug=slug,
            canonical_name=name,
            parent_id=None if parent is None else parent.id,
        )
        self.materials.save(material)
        for alias in aliases:
            self.materials.save_alias(MaterialAlias(material.id, alias))
        return material

    def analogy(self, material: Material, alias: str) -> None:
        self.materials.save_alias(
            MaterialAlias(material.id, alias, analogy=True)
        )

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
        self,
        material: Material,
        status: AcceptedStatus,
        quote: str,
        disposition: Disposition = Disposition.CURBSIDE_RECYCLE,
    ) -> Rule:
        rule = make_rule(
            jurisdiction_id=self.colorado.id,
            material_id=material.id,
            source_document_id=self.state_list.id,
            accepted_status=status,
            disposition=disposition,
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
    rules = rules or MemRuleRepo()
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
        materials=materials or MemMaterialRepo(rules),
        rules=rules,
        sources=sources,
        catch_alls=catch_alls or MemCatchAllRepo(),
        denver=denver,
        colorado=colorado,
        denver_page=denver_page,
        state_list=state_list,
    )


def _answer(result: ItemLookup) -> LayeredAnswer:
    assert isinstance(result.outcome, LayeredAnswer), result
    return result.outcome


def _candidates(result: ItemLookup) -> Candidates:
    assert isinstance(result.outcome, Candidates), result
    return result.outcome


def test_item_no_layer_covers_is_not_found() -> None:
    world = _world()
    _ = world.material("aluminum-can", "aluminum can")

    result = world.look_up().execute("aluminum can", "Denver")

    assert result.outcome == NoEvaluation(
        reason=NoEvaluationReason.UNCERTAIN_MATERIAL
    )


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

    assert result.outcome == NoEvaluation(
        reason=NoEvaluationReason.UNCERTAIN_MATERIAL
    )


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


def _egg_carton_world() -> _World:
    world = _world()
    pulp = world.material("pulp", "molded pulp", "cardboard egg carton")
    cardboard = world.material("cardboard", "cardboard")
    carton = world.material("carton", "carton")
    _ = world.denver_rule(cardboard, AcceptedStatus.ACCEPTED, "Cardboard")
    _ = world.denver_rule(carton, AcceptedStatus.ACCEPTED, "Milk cartons")
    _ = world.state_rule(pulp, AcceptedStatus.ACCEPTED, "Molded pulp")
    return world


@pytest.mark.parametrize(
    "item", ["cardboard egg carton", "old cardboard egg cartons"]
)
def test_an_item_the_city_has_only_words_of_is_not_confirmed(
    item: str,
) -> None:
    world = _egg_carton_world()

    answer = _answer(world.look_up().execute(item, "Denver"))

    assert answer.status is AnswerStatus.NOT_CONFIRMED
    assert [s.quote for s in answer.layers] == ["Molded pulp"]


@pytest.mark.parametrize(
    ("alias", "item"),
    [
        # The city's words leave only "blue", which the state leaves too.
        ("cardboard carton", "blue cardboard carton"),
        # The city's own line says "milk".
        ("cardboard milk carton", "cardboard milk carton"),
    ],
)
def test_a_city_whose_words_cover_the_item_is_not_silent(
    alias: str, item: str
) -> None:
    world = _egg_carton_world()
    other = world.material("other", "coated board", alias)
    _ = world.state_rule(other, AcceptedStatus.ACCEPTED, "Coated board")

    result = world.look_up().execute(item, "Denver")

    assert isinstance(result.outcome, Candidates)


def test_a_city_that_sends_a_word_of_the_item_elsewhere_is_not_silent() -> None:
    world = _egg_carton_world()
    for name in ("battery", "lithium"):
        _ = world.denver_rule(
            world.material(name, name),
            AcceptedStatus.ACCEPTED,
            f"Take {name} to the drop-off",
            Disposition.HAZARDOUS_WASTE,
        )
    phone = world.material("phone", "phone part", "lithium phone battery")
    _ = world.state_rule(phone, AcceptedStatus.ACCEPTED, "Phone parts")

    result = world.look_up().execute("lithium phone battery", "Denver")

    assert isinstance(result.outcome, Candidates)


def test_a_city_that_refuses_a_word_of_the_item_is_not_silent() -> None:
    world = _egg_carton_world()
    foam = world.material("foam", "styrofoam")
    _ = world.denver_rule(foam, AcceptedStatus.REJECTED, "No styrofoam")
    egg = world.material("ps", "expanded foam", "styrofoam egg carton")
    _ = world.state_rule(egg, AcceptedStatus.ACCEPTED, "Expanded foam")

    result = world.look_up().execute("styrofoam egg carton", "Denver")

    assert isinstance(result.outcome, Candidates)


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

    assert result.outcome == NoEvaluation(
        reason=NoEvaluationReason.STATUS_NOT_STATED
    )


def test_city_option_item_with_no_catch_all_is_refused_as_incomplete() -> None:
    world = _world()
    film = world.material("plastic-film", "plastic film")
    other = world.material("steel-can", "steel can")
    _ = world.denver_rule(other, AcceptedStatus.ACCEPTED, "Steel cans")
    _ = world.state_rule(film, AcceptedStatus.CONDITIONAL, "Plastic film")

    result = world.look_up().execute("plastic film", "Denver")

    assert result.outcome == NoEvaluation(
        reason=NoEvaluationReason.INCOMPLETE_ANSWER
    )


def test_text_matching_two_materials_on_one_layer_gives_candidates() -> None:
    world = _world()
    glass = world.material("glass-jar", "glass jar", "jar")
    plastic = world.material("plastic-jar", "plastic jar", "jar")
    _ = world.denver_rule(glass, AcceptedStatus.ACCEPTED, "Glass jars")
    _ = world.denver_rule(plastic, AcceptedStatus.REJECTED, "Plastic jars")

    found = _candidates(world.look_up().execute("jar", "Denver"))

    assert [
        (c.material.slug, c.qualifier, _status(c.outcome))
        for c in found.candidates
    ] == [
        ("glass-jar", None, AnswerStatus.ACCEPTED),
        ("plastic-jar", None, AnswerStatus.REJECTED),
    ]


def _containers(
    tub: AcceptedStatus,
    disposition: Disposition = Disposition.CURBSIDE_RECYCLE,
    *,
    others: int = 1,
) -> _World:
    """Denver's line on plastic containers, and on some kinds of them."""
    world = _world()
    container = world.material("plastic-container", "plastic container")
    _ = world.denver_rule(
        container, AcceptedStatus.CONDITIONAL, "Plastic containers #1-6"
    )
    for i in range(others):
        kind = world.material(f"kind-{i}", f"plastic kind{i}", parent=container)
        _ = world.denver_rule(kind, AcceptedStatus.ACCEPTED, f"Kind {i}")
    last = world.material("plastic-tub", "plastic tub", parent=container)
    _ = world.denver_rule(last, tub, "Plastic tubs", disposition)
    return world


def test_a_class_with_one_kind_keeps_its_own_line() -> None:
    agreeing = _containers(AcceptedStatus.ACCEPTED, others=0)
    refused = _containers(AcceptedStatus.REJECTED, others=0)

    answer = _answer(agreeing.look_up().execute("plastic container", "Denver"))
    asked = refused.look_up().execute("plastic container", "Denver").outcome

    assert [s.quote for s in answer.layers] == ["Plastic containers #1-6"]
    assert isinstance(asked, Candidates)
    assert [c.material.slug for c in asked.candidates] == [
        "plastic-container",
        "plastic-tub",
    ]


def test_a_class_said_with_another_word_is_still_asked_about() -> None:
    world = _containers(AcceptedStatus.ACCEPTED)
    tub = world.materials.find_by_slug("plastic-tub")
    assert tub is not None
    _ = _qualified(world, tub, "empty", "Empty tubs")

    outcome = world.look_up().execute("empty plastic container", "Denver")

    assert isinstance(outcome.outcome, Candidates)


def test_a_class_another_layer_asks_about_keeps_its_kinds_own_lines() -> None:
    world = _containers(AcceptedStatus.ACCEPTED)
    for slug in ("kind-0", "plastic-tub"):
        kind = world.materials.find_by_slug(slug)
        assert kind is not None
        _ = world.state_rule(kind, AcceptedStatus.ACCEPTED, f"State {slug}")

    outcome = world.look_up().execute("plastic container", "Denver").outcome

    assert isinstance(outcome, Candidates)
    quotes = {
        s.quote
        for c in outcome.candidates
        if isinstance(c.outcome, LayeredAnswer)
        for s in c.outcome.layers
    }
    assert "Plastic tubs" in quotes
    assert "Plastic containers #1-6" not in quotes


def _stamped_world() -> _World:
    """Denver takes plastic containers, but none without the stamp."""
    world = _world()
    container = world.material("plastic-container", "plastic container")
    _ = world.denver_rule(
        container, AcceptedStatus.ACCEPTED, "Plastic containers"
    )
    unstamped = _qualified(
        world,
        container,
        "without the RIC #1-7 stamp",
        "Containers without the RIC #1-7 stamp",
    )
    world.rules.save(
        dataclasses.replace(unstamped, accepted_status=AcceptedStatus.REJECTED)
    )
    return world


def test_a_state_a_line_leaves_out_does_not_pick_that_line() -> None:
    look_up = _stamped_world().look_up()

    outcome = look_up.execute("#7 plastic container", "Denver").outcome

    assert outcome == NoEvaluation(NoEvaluationReason.UNCOVERED_QUALIFIER)


def test_an_item_that_leaves_the_state_out_too_picks_that_line() -> None:
    look_up = _stamped_world().look_up()

    result = look_up.execute("plastic container without a stamp", "Denver")

    assert _answer(result).status is AnswerStatus.REJECTED


def test_a_class_is_answered_by_its_own_line_when_its_kinds_agree() -> None:
    world = _containers(AcceptedStatus.ACCEPTED)

    result = world.look_up().execute("plastic container", "Denver")

    answer = _answer(result)
    assert answer.status is AnswerStatus.CONDITIONAL
    assert [s.quote for s in answer.layers] == ["Plastic containers #1-6"]


@pytest.mark.parametrize(
    "world",
    [
        _containers(AcceptedStatus.REJECTED),
        _containers(AcceptedStatus.UNKNOWN),
        _containers(AcceptedStatus.ACCEPTED, Disposition.DROPOFF),
        _containers(AcceptedStatus.REJECTED, others=AMBIGUOUS_CAP),
    ],
    ids=["refused", "not stated", "taken elsewhere", "past the listed ones"],
)
def test_a_class_with_a_kind_handled_otherwise_is_asked_about(
    world: _World,
) -> None:
    outcome = world.look_up().execute("plastic container", "Denver").outcome

    assert isinstance(outcome, Candidates)


def test_parent_material_gives_its_children_as_candidates() -> None:
    world = _world()
    box = world.material("box", "box")
    pizza = world.material("pizza-box", "pizza box", parent=box)
    shipping = world.material("shipping-box", "shipping box", parent=box)
    _ = world.denver_rule(pizza, AcceptedStatus.ACCEPTED, "Pizza boxes")
    _ = world.denver_rule(shipping, AcceptedStatus.ACCEPTED, "Shipping boxes")

    found = _candidates(world.look_up().execute("box", "Denver"))

    assert {c.material.slug for c in found.candidates} == {
        "pizza-box",
        "shipping-box",
    }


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

    found = _candidates(world.look_up().execute("paint", "Denver"))

    [candidate] = found.candidates
    assert candidate.qualifier == "up to 5 gallons"
    assert _status(candidate.outcome) is AnswerStatus.ACCEPTED


def test_city_material_and_state_alias_give_one_layered_answer() -> None:
    world = _world()
    box = world.material("pizza-box", "pizza box")
    paper = world.material("paper-packaging", "Paper packaging", "pizza box")
    _ = world.denver_rule(box, AcceptedStatus.ACCEPTED, "Pizza boxes")
    _ = world.state_rule(paper, AcceptedStatus.ACCEPTED, "Paper packaging")
    world.similar[world.denver.id] = [(box.id, 0.8)]
    world.similar[world.colorado.id] = [(paper.id, 0.75)]

    result = world.look_up().execute("piza boxx", "Denver")

    answer = _answer(result)
    assert answer.deciding_layer is Layer.LOCAL
    assert [
        (s.layer, s.material.slug if s.material else None)
        for s in answer.layers
    ] == [
        (Layer.LOCAL, "pizza-box"),
        (Layer.STATE, "paper-packaging"),
    ]
    assert result.reading.layers == (
        LayerReading(Layer.LOCAL, MaterialRef("pizza box", "pizza-box"), None),
        LayerReading(
            Layer.STATE,
            MaterialRef("Paper packaging", "paper-packaging"),
            "pizza box",
        ),
    )


def test_a_miss_on_every_layer_is_not_found_with_the_closest() -> None:
    world = _world()
    foil = world.material("aluminum-foil", "aluminum foil")
    _ = world.denver_rule(foil, AcceptedStatus.ACCEPTED, "Foil")
    world.similar[world.denver.id] = [(foil.id, 0.3)]

    result = world.look_up().execute("tinfoyl", "Denver")

    assert result.outcome == NoEvaluation(
        reason=NoEvaluationReason.UNCERTAIN_MATERIAL,
        closest=("aluminum foil",),
    )
    assert result.reading.item == "tinfoyl"


def _status(outcome: LayeredAnswer | NoEvaluation) -> AnswerStatus:
    assert isinstance(outcome, LayeredAnswer), outcome
    return outcome.status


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
    rules = _Rules()
    repos = (_Places(), _Materials(rules), rules, _Sources(), _CatchAlls())
    world = _world(*repos)
    can = world.material("aluminum-can", "aluminum can")
    metal = world.material("metal-containers", "Metal cans", "aluminum can")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Aluminum cans")
    _ = world.state_rule(metal, AcceptedStatus.ACCEPTED, "Metal cans")
    for repo in repos:
        repo.sealed = True

    answer = _answer(world.look_up().execute("aluminum can", "Denver"))

    assert answer.status is AnswerStatus.ACCEPTED


# -- qualifiers and unrecognized words (Task 3.5) ------------------------------


def _qualified(
    world: _World,
    material: Material,
    qualifier: str,
    quote: str,
    disposition: Disposition = Disposition.CURBSIDE_RECYCLE,
) -> Rule:
    rule = make_rule(
        jurisdiction_id=world.denver.id,
        material_id=material.id,
        source_document_id=world.denver_page.id,
        qualifier=qualifier,
        source_quote=quote,
        disposition=disposition,
    )
    world.rules.save(rule)
    return rule


def test_greasy_pizza_box_quotes_denver_exception_with_state_beneath() -> None:
    world = _world()
    pizza = world.material("pizza-box", "pizza box")
    paper = world.material("paper", "mixed paper")
    category = world.material("paper-packaging", "Paper packaging", "pizza box")
    exception = (
        "Non-greasy pizza boxes (recycle the clean part and discard the"
        " greasy or soiled portion)"
    )
    _ = world.denver_rule(pizza, AcceptedStatus.ACCEPTED, exception)
    _ = _qualified(world, paper, "wet or greasy", "Wet or greasy paper: trash")
    _ = world.state_rule(category, AcceptedStatus.ACCEPTED, "Paper packaging")

    result = world.look_up().execute("greasy pizza box", "Denver")

    answer = _answer(result)
    assert answer.deciding_layer is Layer.LOCAL
    assert [(s.layer, s.quote) for s in answer.layers] == [
        (Layer.LOCAL, exception),
        (Layer.STATE, "Paper packaging"),
    ]
    assert result.reading.qualifiers == ("greasy",)
    assert result.reading.unrecognized == ()
    assert answer.notes == (Note(NoteCode.HAULER_MAY_DIFFER),)


def test_a_qualified_rule_naming_the_qualifier_decides_its_layer() -> None:
    world = _world()
    pizza = world.material("pizza-box", "pizza box")
    _ = world.denver_rule(pizza, AcceptedStatus.ACCEPTED, "Pizza boxes")
    _ = _qualified(
        world,
        pizza,
        "greasy",
        "Greasy pizza boxes: compost",
        Disposition.COMPOST,
    )

    plain = _answer(world.look_up().execute("pizza box", "Denver"))
    greasy = _answer(world.look_up().execute("greasy pizza box", "Denver"))

    assert [s.quote for s in plain.layers] == ["Pizza boxes"]
    assert [s.quote for s in greasy.layers] == ["Greasy pizza boxes: compost"]
    assert greasy.action is not None
    assert greasy.action.disposition == "compost"


def _wet_paper_world(
    name: str,
    disposition: Disposition = Disposition.CURBSIDE_RECYCLE,
    refused: AcceptedStatus = AcceptedStatus.REJECTED,
) -> _World:
    """An item Denver takes, and Denver's line on wet or greasy paper."""
    world = _world()
    item = world.material("item", name)
    paper = world.material("paper", "paper")
    _ = world.denver_rule(item, AcceptedStatus.ACCEPTED, name, disposition)
    line = _qualified(world, paper, "wet or greasy", "Wet or greasy paper")
    world.rules.save(dataclasses.replace(line, accepted_status=refused))
    return world


@pytest.mark.parametrize("item", ["wet newspaper", "greasy newspaper"])
def test_a_state_refused_for_a_substance_is_refused_for_things_made_of_it(
    item: str,
) -> None:
    world = _wet_paper_world("newspaper")

    result = world.look_up().execute(item, "Denver")

    answer = _answer(result)
    assert answer.status is AnswerStatus.REJECTED
    assert [s.quote for s in answer.layers] == ["Wet or greasy paper"]


@pytest.mark.parametrize(
    ("qualifier", "quote", "item"),
    [
        ("not dry", "Paper that is not dry", "dry newspaper"),
        ("wet or greasy", "Wet or greasy paper", "not wet newspaper"),
        ("food-soiled", "Food-soiled paper", "food newspaper"),
    ],
)
def test_a_refusal_needs_its_whole_state_said_of_the_item(
    qualifier: str, quote: str, item: str
) -> None:
    world = _wet_paper_world("newspaper")
    paper = world.materials.find_by_slug("paper")
    assert paper is not None
    refusal = _qualified(world, paper, qualifier, quote)
    world.rules.save(
        dataclasses.replace(refusal, accepted_status=AcceptedStatus.REJECTED)
    )

    outcome = world.look_up().execute(item, "Denver").outcome

    assert not (
        isinstance(outcome, LayeredAnswer)
        and outcome.status is AnswerStatus.REJECTED
    )


def _refused_bag(
    refused: Disposition = Disposition.LANDFILL,
    status: AcceptedStatus = AcceptedStatus.REJECTED,
) -> _World:
    """A bag Denver has one plain rule on, where "greasy" and "clean" are
    states some rule names."""
    world = _wet_paper_world("newspaper")
    bag = world.material("plastic-bag", "plastic bag")
    _ = world.denver_rule(bag, status, "No plastic bags", refused)
    foil = world.material("foil", "foil")
    _ = _qualified(world, foil, "clean", "Clean foil")
    return world


def test_an_item_the_city_refuses_is_refused_greasy_too() -> None:
    result = _refused_bag().look_up().execute("greasy plastic bag", "Denver")

    answer = _answer(result)
    assert answer.status is AnswerStatus.REJECTED
    assert [s.quote for s in answer.layers] == ["No plastic bags"]
    assert Note(NoteCode.UNVERIFIED_WORD, word="greasy") in answer.notes


@pytest.mark.parametrize(
    ("world", "item"),
    [
        (_refused_bag(), "clean plastic bag"),
        (_refused_bag(Disposition.DROPOFF), "greasy plastic bag"),
        (
            _refused_bag(Disposition.CURBSIDE_RECYCLE, AcceptedStatus.ACCEPTED),
            "greasy plastic bag",
        ),
    ],
    ids=["cleaner", "taken elsewhere", "accepted"],
)
def test_no_other_state_borrows_the_plain_answer(
    world: _World, item: str
) -> None:
    outcome = world.look_up().execute(item, "Denver").outcome

    assert outcome == NoEvaluation(NoEvaluationReason.UNCOVERED_QUALIFIER)


_CLEAN_STEP = "Please ensure all containers are empty and free of food."


def _jar_world(
    step: str = _CLEAN_STEP,
    status: AcceptedStatus = AcceptedStatus.ACCEPTED,
    disposition: Disposition = Disposition.CURBSIDE_RECYCLE,
) -> _World:
    """A jar Denver has one plain rule on, with one step, where "greasy" is
    a state some rule names."""
    world = _wet_paper_world("newspaper")
    jar = world.material("glass-jar", "glass jar")
    rule = world.denver_rule(jar, status, "Glass jars", disposition)
    world.rules.save(dataclasses.replace(rule, preparation_steps=(step,)))
    return world


def test_a_container_with_food_in_it_is_taken_once_clean() -> None:
    """A quote that names food in passing does not cover food left inside."""
    world = _jar_world()
    tin = world.material("tin-can", "tin can")
    rule = world.denver_rule(tin, AcceptedStatus.ACCEPTED, "Pet food tins")
    world.rules.save(dataclasses.replace(rule, qualifier="food"))
    jar = world.materials.find_by_slug("glass-jar")
    assert jar is not None
    [own] = world.rules.find_for(world.denver.id, jar.id)
    world.rules.save(dataclasses.replace(own, source_quote="Pet food jars"))

    answer = _answer(world.look_up().execute("glass jar with food", "Denver"))

    assert answer.status is AnswerStatus.CONDITIONAL


@pytest.mark.parametrize("state", ["greasy", "dirty", "soiled", "moldy"])
def test_a_dirty_container_is_taken_once_clean(state: str) -> None:
    result = _jar_world().look_up().execute(f"{state} glass jar", "Denver")

    answer = _answer(result)
    assert answer.status is AnswerStatus.CONDITIONAL
    assert answer.action is not None
    assert answer.action.preparation_steps == (_CLEAN_STEP,)
    assert result.reading.qualifiers == (state,)
    assert result.reading.unrecognized == ()


@pytest.mark.parametrize(
    "step",
    ["Thicker residue may need a quick rinse.", "Containers must be rinsed."],
)
def test_a_rinse_step_also_says_a_dirty_item_is_taken_once_clean(
    step: str,
) -> None:
    result = _jar_world(step).look_up().execute("greasy glass jar", "Denver")

    assert _answer(result).status is AnswerStatus.CONDITIONAL


def test_a_dirty_item_the_state_is_unclear_on_keeps_its_candidates() -> None:
    world = _jar_world()
    for slug in ("clear-glass", "colored-glass"):
        glass = world.material(slug, slug.replace("-", " "), "glass jar")
        _ = world.state_rule(glass, AcceptedStatus.ACCEPTED, slug)

    outcome = world.look_up().execute("greasy glass jar", "Denver").outcome

    assert isinstance(outcome, Candidates)
    for candidate in outcome.candidates:
        assert isinstance(candidate.outcome, LayeredAnswer)
        assert candidate.outcome.status is AnswerStatus.CONDITIONAL


def test_paper_cannot_be_washed_clean() -> None:
    world = _wet_paper_world("newspaper")
    cup = world.material("paper-cup", "paper cup")
    rule = world.denver_rule(cup, AcceptedStatus.ACCEPTED, "Paper cups")
    world.rules.save(
        dataclasses.replace(rule, preparation_steps=(_CLEAN_STEP,))
    )

    result = world.look_up().execute("soiled paper cup", "Denver")

    assert _answer(result).status is AnswerStatus.ACCEPTED
    assert result.reading.unrecognized == ("soiled",)


@pytest.mark.parametrize(
    ("world", "item"),
    [
        (_jar_world("Remove the lid."), "greasy glass jar"),
        (_jar_world("No need to rinse."), "greasy glass jar"),
        (_jar_world("You don't need to rinse."), "greasy glass jar"),
        (_jar_world(disposition=Disposition.DROPOFF), "greasy glass jar"),
        (_jar_world(), "wet glass jar"),
    ],
    ids=[
        "no step",
        "no need to",
        "do not need to",
        "not in the cart",
        "only wet",
    ],
)
def test_a_dirty_item_no_step_covers_gets_no_answer(
    world: _World, item: str
) -> None:
    outcome = world.look_up().execute(item, "Denver").outcome

    assert outcome == NoEvaluation(NoEvaluationReason.UNCOVERED_QUALIFIER)


@pytest.mark.parametrize("item", ["glass jar", "non-greasy glass jar"])
def test_a_clean_container_keeps_its_plain_answer(item: str) -> None:
    answer = _answer(_jar_world().look_up().execute(item, "Denver"))

    assert answer.status is AnswerStatus.ACCEPTED


def test_a_refused_item_with_a_cleaning_step_stays_refused() -> None:
    world = _jar_world(
        status=AcceptedStatus.REJECTED, disposition=Disposition.LANDFILL
    )

    result = world.look_up().execute("greasy glass jar", "Denver")

    assert _answer(result).status is AnswerStatus.REJECTED


def _class_world() -> _World:
    world = _world()
    container = world.material("plastic-container", "plastic container")
    tub = world.material("plastic-tub", "plastic tub", parent=container)
    _ = world.denver_rule(tub, AcceptedStatus.ACCEPTED, "Plastic tubs")
    plain = world.denver_rule(
        container, AcceptedStatus.ACCEPTED, "Plastic containers"
    )
    world.rules.save(
        dataclasses.replace(
            plain, preparation_steps=("We take containers #1-6",)
        )
    )
    unstamped = _qualified(
        world, container, "without the #1-7 stamp", "Without the #1-7 stamp"
    )
    world.rules.save(
        dataclasses.replace(unstamped, accepted_status=AcceptedStatus.REJECTED)
    )
    line = _qualified(world, container, "#7", "We take containers #1-6")
    world.rules.save(
        dataclasses.replace(line, accepted_status=AcceptedStatus.REJECTED)
    )
    return world


def test_a_state_its_class_has_a_line_on_takes_that_line() -> None:
    result = _class_world().look_up().execute("#7 plastic tub", "Denver")

    answer = _answer(result)
    assert answer.status is AnswerStatus.REJECTED
    assert [s.quote for s in answer.layers] == ["We take containers #1-6"]


def test_a_class_named_in_a_state_it_has_a_line_on_takes_that_line() -> None:
    result = _class_world().look_up().execute("#7 plastic container", "Denver")

    answer = _answer(result)
    assert answer.status is AnswerStatus.REJECTED
    assert [s.quote for s in answer.layers] == ["We take containers #1-6"]


def test_a_class_with_a_word_beyond_its_line_is_still_asked_about() -> None:
    world = _class_world()

    result = world.look_up().execute("#7 striped plastic container", "Denver")

    assert isinstance(result.outcome, Candidates)


def _refused_foam_cup(world: _World) -> None:
    container = world.materials.find_by_slug("plastic-container")
    foam = world.material("foam-cup", "foam cup", parent=container)
    _ = world.denver_rule(
        foam, AcceptedStatus.REJECTED, "No foam cups", Disposition.LANDFILL
    )
    bucket = world.material("bucket", "bucket")
    _ = _qualified(world, bucket, "6 gallons", "Buckets")


def test_a_class_line_never_overrides_the_items_own_refusal() -> None:
    world = _class_world()
    _refused_foam_cup(world)

    outcome = world.look_up().execute("#6 foam cup", "Denver").outcome

    assert not (
        isinstance(outcome, LayeredAnswer)
        and outcome.status is not AnswerStatus.REJECTED
    )


def test_a_numbered_class_with_a_refused_kind_gets_no_one_answer() -> None:
    world = _class_world()
    _refused_foam_cup(world)

    outcome = world.look_up().execute("#6 plastic container", "Denver").outcome

    assert isinstance(outcome, Candidates | NoEvaluation)


@pytest.mark.parametrize(
    "item",
    [
        "plastic tub without a lid",
        "7 gallon plastic tub",
        "7 plastic tubs",
        "7 plastic containers",
        "striped #7 plastic tub",
    ],
)
def test_a_class_line_needs_the_very_state_it_is_on(item: str) -> None:
    outcome = _class_world().look_up().execute(item, "Denver").outcome

    assert isinstance(outcome, Candidates | NoEvaluation)


def test_a_label_may_be_said_in_words() -> None:
    result = _class_world().look_up().execute("number 7 plastic tub", "Denver")

    assert _answer(result).status is AnswerStatus.REJECTED


def test_a_class_line_does_not_send_an_item_elsewhere() -> None:
    world = _class_world()
    container = world.materials.find_by_slug("plastic-container")
    pail = world.material("plastic-pail", "plastic pail", parent=container)
    _ = world.denver_rule(
        pail, AcceptedStatus.ACCEPTED, "Plastic pails", Disposition.DROPOFF
    )

    outcome = world.look_up().execute("#1 plastic pail", "Denver").outcome

    assert outcome == NoEvaluation(NoEvaluationReason.UNCOVERED_QUALIFIER)


@pytest.mark.parametrize("number", ["1", "7"])
def test_a_class_with_a_kind_taken_elsewhere_gets_no_one_answer(
    number: str,
) -> None:
    world = _class_world()
    container = world.materials.find_by_slug("plastic-container")
    pail = world.material("plastic-pail", "plastic pail", parent=container)
    _ = world.denver_rule(
        pail, AcceptedStatus.ACCEPTED, "Plastic pails", Disposition.DROPOFF
    )
    look_up = world.look_up()

    for item in (f"#{number} plastic pail", f"#{number} plastic container"):
        outcome = look_up.execute(item, "Denver").outcome
        assert isinstance(outcome, Candidates | NoEvaluation)


def test_a_dirty_item_with_another_unknown_word_is_not_washed() -> None:
    world = _jar_world()
    carton = world.material("carton", "carton")
    rule = world.denver_rule(carton, AcceptedStatus.ACCEPTED, "Milk cartons")
    world.rules.save(
        dataclasses.replace(rule, preparation_steps=(_CLEAN_STEP,))
    )

    outcome = world.look_up().execute("greasy egg carton", "Denver").outcome

    assert outcome == NoEvaluation(NoEvaluationReason.UNCOVERED_QUALIFIER)


@pytest.mark.parametrize(
    "quote",
    [
        "Containers #1-2. We do not take #3-7.",
        "Containers #1-2. #3-7 are not accepted.",
        "Containers #1-2; #3-7 go in the trash",
        "Containers #1-7 except #3-6",
    ],
)
def test_a_range_the_class_leaves_out_is_not_one_it_takes(quote: str) -> None:
    world = _world()
    container = world.material("plastic-container", "plastic container")
    tub = world.material("plastic-tub", "plastic tub", parent=container)
    _ = world.denver_rule(tub, AcceptedStatus.ACCEPTED, "Plastic tubs")
    _ = world.denver_rule(
        container,
        AcceptedStatus.ACCEPTED,
        quote,
    )
    bucket = world.material("bucket", "bucket")
    _ = _qualified(world, bucket, "up to 5 gallons", "Buckets")

    outcome = world.look_up().execute("#5 plastic tub", "Denver").outcome

    assert outcome == NoEvaluation(NoEvaluationReason.UNCOVERED_QUALIFIER)


def test_a_dirty_item_in_a_refused_number_gets_no_answer() -> None:
    world = _class_world()
    paper = world.material("paper", "paper")
    _ = _qualified(world, paper, "greasy", "Greasy paper")

    outcome = world.look_up().execute("greasy #7 plastic tub", "Denver").outcome

    assert outcome == NoEvaluation(NoEvaluationReason.UNCOVERED_QUALIFIER)


@pytest.mark.parametrize("item", ["plastic tub", "plastic container"])
@pytest.mark.parametrize("number", ["1", "5", "6"])
def test_a_number_inside_a_range_is_never_refused_by_the_one_outside(
    number: str, item: str
) -> None:
    world = _class_world()
    bucket = world.material("bucket", "bucket")
    _ = _qualified(world, bucket, "1, 5 or 6 gallons", "Buckets")

    result = world.look_up().execute(f"#{number} {item}", "Denver")

    answer = _answer(result)
    assert answer.status is AnswerStatus.ACCEPTED
    assert [s.quote for s in answer.layers] == ["Plastic containers"]


def test_a_class_line_leaves_the_plain_kind_alone() -> None:
    answer = _answer(_class_world().look_up().execute("plastic tub", "Denver"))

    assert answer.status is AnswerStatus.ACCEPTED
    assert [s.quote for s in answer.layers] == ["Plastic tubs"]


def test_a_class_line_must_name_every_state_the_item_says() -> None:
    world = _class_world()
    paper = world.material("paper", "paper")
    _ = _qualified(world, paper, "wet", "Wet paper")

    outcome = world.look_up().execute("wet #7 plastic tub", "Denver").outcome

    assert outcome == NoEvaluation(NoEvaluationReason.UNCOVERED_QUALIFIER)


def test_the_plain_item_keeps_its_own_answer() -> None:
    world = _wet_paper_world("newspaper")

    answer = _answer(world.look_up().execute("newspaper", "Denver"))

    assert [s.quote for s in answer.layers] == ["newspaper"]


@pytest.mark.parametrize(
    "world",
    [
        # Compost takes a greasy towel that recycling refuses.
        _wet_paper_world("paper towel", Disposition.COMPOST),
        # The line must be on the very substance, not a wider one (D89).
        _wet_paper_world("paperboard towel"),
        # Only a refusal carries over.
        _wet_paper_world("paper towel", refused=AcceptedStatus.ACCEPTED),
    ],
)
def test_a_line_on_a_substance_that_may_not_fit_the_item_is_not_used(
    world: _World,
) -> None:
    name = next(
        m.canonical_name
        for m in world.materials.find_on_place(world.denver.id)
        if "towel" in m.canonical_name
    )

    result = world.look_up().execute(f"greasy {name}", "Denver")

    assert result.outcome == NoEvaluation(
        reason=NoEvaluationReason.UNCOVERED_QUALIFIER
    )


def test_wet_shipping_box_is_refused_as_uncovered_qualifier() -> None:
    world = _world()
    cardboard = world.material("cardboard-box", "cardboard box", "shipping box")
    paper = world.material("paper", "mixed paper")
    _ = world.denver_rule(cardboard, AcceptedStatus.ACCEPTED, "Cardboard boxes")
    _ = world.state_rule(cardboard, AcceptedStatus.ACCEPTED, "Corrugated boxes")
    _ = _qualified(world, paper, "wet or greasy", "Wet or greasy paper: trash")

    result = world.look_up().execute("wet shipping box", "Denver")

    assert result.outcome == NoEvaluation(
        reason=NoEvaluationReason.UNCOVERED_QUALIFIER
    )
    assert result.reading.qualifiers == ("wet",)


def test_a_chipped_glass_jar_answers_glass_jar_with_note() -> None:
    world = _world()
    jar = world.material("glass-jar", "glass jar")
    can = world.material("steel-can", "steel can")
    _ = world.denver_rule(jar, AcceptedStatus.ACCEPTED, "Glass jars")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Steel cans and lids")

    result = world.look_up().execute("chipped glass jar", "Denver")

    answer = _answer(result)
    assert [s.quote for s in answer.layers] == ["Glass jars"]
    assert result.reading.unrecognized == ("chipped",)
    assert Note(NoteCode.UNVERIFIED_WORD, word="chipped") in answer.notes


def test_a_glass_jar_lid_does_not_get_the_jars_answer() -> None:
    world = _world()
    jar = world.material("glass-jar", "glass jar")
    _ = world.denver_rule(jar, AcceptedStatus.ACCEPTED, "Glass jars")

    result = world.look_up().execute("glass jar lid", "Denver")

    assert result.outcome == NoEvaluation(
        reason=NoEvaluationReason.UNCERTAIN_MATERIAL,
        closest=("glass jar",),
    )


@pytest.mark.parametrize("marked", [False, True])
def test_soiled_gift_box_words_are_covered_by_its_alias(marked: bool) -> None:
    world = _world()
    pizza = world.material("pizza-box", "pizza box")
    tissue = world.material("tissue", "tissue paper")
    _ = world.denver_rule(pizza, AcceptedStatus.ACCEPTED, "Pizza boxes")
    _ = _qualified(world, tissue, "soiled", "Soiled tissue: trash")
    if marked:
        world.analogy(pizza, "soiled gift box")
    else:
        world.materials.save_alias(MaterialAlias(pizza.id, "soiled gift box"))

    result = world.look_up().execute("soiled gift box", "Denver")

    answer = _answer(result)
    assert result.reading.qualifiers == ()
    assert result.reading.unrecognized == ()
    assert not any(n.code is NoteCode.UNVERIFIED_WORD for n in answer.notes)


def test_canonical_name_words_and_stopwords_are_not_checked() -> None:
    world = _world()
    box = world.material("cardboard-box", "cardboard box")
    _ = world.denver_rule(box, AcceptedStatus.ACCEPTED, "Cardboard boxes")
    world.similar[world.denver.id] = [(box.id, 0.8)]

    result = world.look_up().execute("a box of cardboard", "Denver")

    answer = _answer(result)
    assert answer.status is AnswerStatus.ACCEPTED
    assert answer.notes == (Note(NoteCode.HAULER_MAY_DIFFER),)
    assert result.reading.unrecognized == ()


def test_only_qualified_rules_give_one_candidate_per_qualifier() -> None:
    world = _world()
    paint = world.material("paint-can", "paint can")
    _ = _qualified(
        world,
        paint,
        "up to 5 gallons",
        "Paint up to 5 gallons: drop-off",
        Disposition.DROPOFF,
    )
    _ = _qualified(
        world,
        paint,
        "over 5 gallons",
        "Paint over 5 gallons: hazardous waste",
        Disposition.HAZARDOUS_WASTE,
    )

    found = _candidates(world.look_up().execute("paint can", "Denver"))

    assert [
        (c.qualifier, _answer_of(c.outcome).action) for c in found.candidates
    ] == [
        ("up to 5 gallons", Action(disposition="drop-off")),
        ("over 5 gallons", Action(disposition="hazardous waste")),
    ]
    assert {c.material.slug for c in found.candidates} == {"paint-can"}


def _answer_of(outcome: LayeredAnswer | NoEvaluation) -> LayeredAnswer:
    assert isinstance(outcome, LayeredAnswer), outcome
    return outcome


# -- owner analogies (Task 3.6) ------------------------------------------------


def _pizza_world() -> tuple[_World, Material, Rule]:
    world = _world()
    pizza = world.material("pizza-box", "pizza box")
    rule = make_rule(
        jurisdiction_id=world.denver.id,
        material_id=pizza.id,
        source_document_id=world.denver_page.id,
        source_quote=(
            "Non-greasy pizza boxes (recycle the clean part and discard the"
            " greasy or soiled portion)"
        ),
        preparation_steps=("Cut out the soiled part",),
    )
    world.rules.save(rule)
    return world, pizza, rule


def test_analogy_alias_gives_the_basis_rule_action() -> None:
    world, pizza, _ = _pizza_world()
    world.analogy(pizza, "soiled gift box")

    answer = _answer(world.look_up().execute("soiled gift box", "Denver"))

    assert answer.action is not None
    assert answer.action.disposition == "recycling"
    assert answer.action.preparation_steps == ("Cut out the soiled part",)


def test_analogy_alias_names_its_basis_material() -> None:
    world, pizza, _ = _pizza_world()
    world.analogy(pizza, "soiled gift box")

    answer = _answer(world.look_up().execute("soiled gift box", "Denver"))

    assert Note(
        NoteCode.BASIS, material=MaterialRef("pizza box", "pizza-box")
    ) in (answer.notes)


def test_unmarked_alias_adds_no_basis_note() -> None:
    world, pizza, _ = _pizza_world()
    world.materials.save_alias(MaterialAlias(pizza.id, "soiled gift box"))

    answer = _answer(world.look_up().execute("soiled gift box", "Denver"))

    assert answer.status is AnswerStatus.ACCEPTED
    assert not any(n.code is NoteCode.BASIS for n in answer.notes)


@pytest.mark.parametrize("marked", [True, False])
def test_only_a_marked_alias_picks_a_qualified_rule(marked: bool) -> None:
    world = _world()
    box = world.material("cardboard-box", "cardboard box")
    _ = _qualified(world, box, "wet", "Wet boxes: trash", Disposition.LANDFILL)
    _ = _qualified(world, box, "dry", "Dry boxes: recycle")
    if marked:
        world.analogy(box, "wet box")
    else:
        world.materials.save_alias(MaterialAlias(box.id, "wet box"))

    result = world.look_up().execute("wet box", "Denver")

    if marked:
        answer = _answer(result)
        assert [s.quote for s in answer.layers] == ["Wet boxes: trash"]
    else:
        assert [c.qualifier for c in _candidates(result).candidates] == [
            "wet",
            "dry",
        ]


def test_an_alias_word_picks_its_line_when_every_line_says_the_same() -> None:
    world = _world()
    box = world.material("paperboard-box", "paperboard box", "cereal box")
    _ = _qualified(world, box, "cereal or cracker", "Cereal and cracker boxes")
    _ = _qualified(world, box, "frozen food", "Frozen food boxes")

    answer = _answer(world.look_up().execute("cereal box", "Denver"))

    assert [s.quote for s in answer.layers] == ["Cereal and cracker boxes"]


def _packing_peanuts(second_quote: str) -> ItemLookup:
    world = _world()
    line = "Styrofoam and packing peanuts"
    for slug, quote in (("peanut", line), ("foam", second_quote)):
        material = world.material(slug, f"plastic {slug}", "packing peanuts")
        _ = world.denver_rule(
            material, AcceptedStatus.REJECTED, quote, Disposition.LANDFILL
        )
    return world.look_up().execute("packing peanuts", "Denver")


def test_candidates_that_all_give_one_answer_are_that_answer() -> None:
    answer = _answer(_packing_peanuts("Styrofoam and packing peanuts"))

    assert answer.status is AnswerStatus.REJECTED
    assert len(answer.layers) == 1


def test_candidates_with_different_evidence_are_still_asked_about() -> None:
    found = _candidates(_packing_peanuts("Foam blocks"))

    assert {c.material.slug for c in found.candidates} == {"peanut", "foam"}


def test_candidates_that_hold_only_when_attached_are_asked_about() -> None:
    world = _world()
    quote = "Attached lids and caps are fine. Loose ones go in the trash."
    for slug in ("lid", "cap"):
        material = world.material(slug, slug, "bottle top")
        _ = _qualified(world, material, "attached to bottle", quote)

    found = _candidates(world.look_up().execute("loose bottle top", "Denver"))

    assert {c.qualifier for c in found.candidates} == {"attached to bottle"}


def test_a_list_of_candidates_cut_short_is_still_asked_about() -> None:
    world = _world()
    bag = world.material("plastic-bag", "plastic bag")
    names = ("bread", "chip", "dry cleaning", "grocery", "produce", "trash")
    for name in names:
        child = world.material(name, f"{name} bag", parent=bag)
        _ = world.denver_rule(
            child,
            AcceptedStatus.ACCEPTED
            if name == names[-1]
            else AcceptedStatus.REJECTED,
            "Trash bags: yes" if name == names[-1] else "No plastic bags",
        )

    _ = _candidates(world.look_up().execute("plastic bag", "Denver"))


def test_one_layers_agreement_does_not_hide_another_vague_layer() -> None:
    world = _world()
    for slug in ("peanut", "foam"):
        local = world.material(slug, f"plastic {slug}", "packing peanuts")
        state = world.material(f"s-{slug}", f"state {slug}", "packing peanuts")
        _ = world.denver_rule(local, AcceptedStatus.REJECTED, "No foam")
        _ = world.state_rule(state, AcceptedStatus.ACCEPTED, f"State {slug}")

    _ = _candidates(world.look_up().execute("packing peanuts", "Denver"))


def test_an_analogy_word_no_rule_names_is_never_refused() -> None:
    world, pizza, _ = _pizza_world()
    tissue = world.material("tissue", "tissue paper")
    _ = _qualified(world, tissue, "festive", "Festive tissue: trash")
    world.analogy(pizza, "festive gift box")

    result = world.look_up().execute("festive gift box", "Denver")

    answer = _answer(result)
    assert answer.status is AnswerStatus.ACCEPTED
    assert Note(
        NoteCode.BASIS, material=MaterialRef("pizza box", "pizza-box")
    ) in (answer.notes)


# -- every word of a vague or misspelled item is read (Task 3.4, 3.5) ---------


def _greasy_exception(world: _World, material: Material) -> Rule:
    rule = make_rule(
        jurisdiction_id=world.denver.id,
        material_id=material.id,
        source_document_id=world.denver_page.id,
        accepted_status=AcceptedStatus.REJECTED,
        disposition=Disposition.LANDFILL,
        qualifier="wet or greasy",
        source_quote="Wet or greasy pizza boxes: trash",
    )
    world.rules.save(rule)
    return rule


def _box_world() -> _World:
    world = _world()
    box = world.material("box", "box")
    pizza = world.material("pizza-box", "pizza box", parent=box)
    shipping = world.material("shipping-box", "shipping box", parent=box)
    _ = world.denver_rule(pizza, AcceptedStatus.ACCEPTED, "Pizza boxes")
    _ = _greasy_exception(world, pizza)
    _ = world.denver_rule(shipping, AcceptedStatus.ACCEPTED, "Shipping boxes")
    return world


@pytest.mark.parametrize(
    "item", ["non-greasy pizza box", "not greasy pizza box"]
)
def test_negated_qualifier_answers_the_plain_item(item: str) -> None:
    world = _box_world()

    result = world.look_up().execute(item, "Denver")

    answer = _answer(result)
    assert answer.status is AnswerStatus.ACCEPTED
    assert [s.quote for s in answer.layers] == ["Pizza boxes"]
    assert result.reading.qualifiers == ()
    assert "greasy" in result.reading.unrecognized


def test_candidate_material_is_decided_by_its_unqualified_rule() -> None:
    world = _box_world()

    found = _candidates(world.look_up().execute("box", "Denver"))

    by_slug = {c.material.slug: c for c in found.candidates}
    pizza = _answer_of(by_slug["pizza-box"].outcome)
    assert by_slug["pizza-box"].qualifier is None
    assert pizza.status is AnswerStatus.ACCEPTED
    assert [s.quote for s in pizza.layers] == ["Pizza boxes"]
    assert not any(n.code is NoteCode.TIEBREAK_FOLLOWED for n in pizza.notes)


def test_candidate_answer_carries_the_state_layer_on_that_candidate() -> None:
    world = _world()
    box = world.material("box", "box")
    pizza = world.material("pizza-box", "pizza box", parent=box)
    shipping = world.material("shipping-box", "shipping box", parent=box)
    _ = world.denver_rule(pizza, AcceptedStatus.ACCEPTED, "Pizza boxes")
    _ = world.denver_rule(shipping, AcceptedStatus.ACCEPTED, "Shipping boxes")
    _ = world.state_rule(
        pizza, AcceptedStatus.REJECTED, "State: pizza boxes not collected"
    )
    _ = world.state_rule(
        shipping, AcceptedStatus.ACCEPTED, "State: shipping boxes"
    )

    found = _candidates(world.look_up().execute("box", "Denver"))
    direct = _answer(world.look_up().execute("pizza box", "Denver"))

    by_slug = {c.material.slug: c for c in found.candidates}
    candidate = _answer_of(by_slug["pizza-box"].outcome)
    assert candidate.status is AnswerStatus.CONFLICTED
    assert [(s.layer, s.quote) for s in candidate.layers] == [
        (Layer.LOCAL, "Pizza boxes"),
        (Layer.STATE, "State: pizza boxes not collected"),
    ]
    assert candidate == direct


def test_vague_item_qualifier_picks_each_candidates_rule() -> None:
    world = _box_world()

    result = world.look_up().execute("greasy box", "Denver")

    found = _candidates(result)
    assert result.reading.qualifiers == ("greasy",)
    by_slug = {c.material.slug: c.outcome for c in found.candidates}
    assert _status(by_slug["pizza-box"]) is AnswerStatus.REJECTED
    assert by_slug["shipping-box"] == NoEvaluation(
        reason=NoEvaluationReason.UNCOVERED_QUALIFIER
    )
    direct = world.look_up().execute("greasy shipping box", "Denver")
    assert direct.outcome == by_slug["shipping-box"]


def test_candidate_holding_only_qualified_rules_gives_a_line_each() -> None:
    world = _world()
    box = world.material("box", "box")
    pizza = world.material("pizza-box", "pizza box", parent=box)
    shipping = world.material("shipping-box", "shipping box", parent=box)
    _ = _greasy_exception(world, pizza)
    _ = _qualified(world, pizza, "clean", "Clean pizza boxes: recycle")
    _ = world.denver_rule(shipping, AcceptedStatus.ACCEPTED, "Shipping boxes")

    found = _candidates(world.look_up().execute("box", "Denver"))

    assert sorted(
        (c.material.slug, c.qualifier or "") for c in found.candidates
    ) == [
        ("pizza-box", "clean"),
        ("pizza-box", "wet or greasy"),
        ("shipping-box", ""),
    ]


def _misspelled_pizza_world() -> _World:
    world = _world()
    pizza = world.material("pizza-box", "pizza box")
    _ = world.denver_rule(pizza, AcceptedStatus.ACCEPTED, "Pizza boxes")
    _ = _greasy_exception(world, pizza)
    world.similar[world.denver.id] = [(pizza.id, 0.72)]
    return world


def test_misspelled_item_qualifier_picks_the_qualified_rule() -> None:
    world = _misspelled_pizza_world()

    result = world.look_up().execute("greasy piza boxs", "Denver")

    answer = _answer(result)
    assert answer.status is AnswerStatus.REJECTED
    assert [s.quote for s in answer.layers] == [
        "Wet or greasy pizza boxes: trash"
    ]
    assert result.reading.qualifiers == ("greasy",)


def test_misspelled_item_keeps_a_qualifier_its_analogy_alias_holds() -> None:
    world = _world()
    pizza = world.material("pizza-box", "pizza box")
    world.analogy(pizza, "soiled gift box")
    _ = world.denver_rule(pizza, AcceptedStatus.ACCEPTED, "Pizza boxes")
    _ = _qualified(world, pizza, "soiled", "Soiled pizza boxes: trash")
    world.similar[world.denver.id] = [(pizza.id, 0.72)]

    result = world.look_up().execute("soiled piza box", "Denver")

    answer = _answer(result)
    assert result.reading.qualifiers == ("soiled",)
    assert [s.quote for s in answer.layers] == ["Soiled pizza boxes: trash"]


def test_misspelled_item_with_an_uncovered_qualifier_is_refused() -> None:
    world = _misspelled_pizza_world()
    paper = world.material("paper", "mixed paper")
    _ = _qualified(world, paper, "soggy", "Soggy paper: trash")

    result = world.look_up().execute("soggy piza boxs", "Denver")

    assert result.outcome == NoEvaluation(
        reason=NoEvaluationReason.UNCOVERED_QUALIFIER
    )
    assert result.reading.qualifiers == ("soggy",)


def test_misspelled_item_notes_its_unknown_word() -> None:
    world = _misspelled_pizza_world()

    result = world.look_up().execute("crumpled piza boxs", "Denver")

    answer = _answer(result)
    assert answer.status is AnswerStatus.ACCEPTED
    assert result.reading.unrecognized == ("crumpled",)
    assert Note(NoteCode.UNVERIFIED_WORD, word="crumpled") in answer.notes


def test_zip_spanning_places_lists_the_candidate_places() -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Aluminum cans")

    result = world.look_up().execute("aluminum can", "80012")

    assert result.outcome == PlaceCandidates(
        places=(
            PlaceRef(name="Aurora", slug="aurora-co-us"),
            PlaceRef(name="Denver", slug="denver-co-us"),
        )
    )
    assert result.reading.layers == ()


@pytest.mark.parametrize("location", ["Austin, TX", "10001", "Denver, TX", ""])
def test_location_outside_colorado_is_refused(location: str) -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Aluminum cans")

    result = world.look_up().execute("aluminum can", location)

    assert result.outcome == NoEvaluation(
        reason=NoEvaluationReason.OUT_OF_JURISDICTION
    )


def test_denver_zip_answers_from_denver() -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Aluminum cans")

    answer = _answer(world.look_up().execute("aluminum can", "80202"))

    assert answer.place == PlaceRef(name="Denver", slug="denver-co-us")
    assert answer.deciding_layer is Layer.LOCAL


BOULDER = PlaceRef(name="Boulder", slug="boulder-co-us")


def _boulder(
    status: AcceptedStatus,
    disposition: Disposition = Disposition.CURBSIDE_RECYCLE,
    today: date = TODAY,
) -> LayeredAnswer:
    """An item only the state lists, looked up in Boulder, a Colorado
    city with no stored place."""
    world = _world()
    tub = world.material("pp-rigid", "Polypropylene rigid", "yogurt tub")
    _ = world.state_rule(tub, status, "PP rigid packaging", disposition)
    answer = _answer(world.look_up(today).execute("yogurt tub", "Boulder"))
    assert answer.place == BOULDER
    assert [(s.layer, s.place) for s in answer.layers] == [
        (Layer.STATE, PlaceRef(name="Colorado", slug="colorado-us"))
    ]
    assert not any(n.code is NoteCode.CITY_HELP for n in answer.notes)
    return answer


def test_city_without_local_layer_state_list_item_makes_no_cart_claim() -> None:
    answer = _boulder(AcceptedStatus.ACCEPTED)

    assert answer.status is AnswerStatus.NOT_CONFIRMED
    assert answer.deciding_layer is None
    assert answer.action is None
    assert Note(NoteCode.PROGRAM_MAY_DIFFER) in answer.notes
    assert (
        Note(NoteCode.STATE_REQUIRES_COLLECTION, by=STATE_LIST_REQUIRED_FROM)
        in answer.notes
    )


@pytest.mark.parametrize("today", [STATE_LIST_REQUIRED_FROM, date(2031, 6, 1)])
def test_city_without_local_layer_state_list_item_from_phase_in_state_decides(
    today: date,
) -> None:
    answer = _boulder(AcceptedStatus.ACCEPTED, today=today)

    assert answer.status is AnswerStatus.ACCEPTED
    assert answer.deciding_layer is Layer.STATE
    assert answer.action == Action(disposition="recycling")
    assert Note(NoteCode.PROGRAM_MAY_DIFFER) in answer.notes


@pytest.mark.parametrize("today", [TODAY, STATE_LIST_REQUIRED_FROM])
def test_city_without_local_layer_city_option_item_is_left_to_city(
    today: date,
) -> None:
    answer = _boulder(AcceptedStatus.CONDITIONAL, today=today)

    assert answer.status is AnswerStatus.NOT_CONFIRMED
    assert answer.deciding_layer is None
    assert answer.action is None
    assert Note(NoteCode.LEFT_TO_CITY) in answer.notes
    assert Note(NoteCode.PROGRAM_MAY_DIFFER) in answer.notes


@pytest.mark.parametrize("today", [TODAY, STATE_LIST_REQUIRED_FROM])
def test_city_without_local_layer_not_collected_item_state_decides_rejected(
    today: date,
) -> None:
    answer = _boulder(AcceptedStatus.REJECTED, Disposition.UNKNOWN, today)

    assert answer.status is AnswerStatus.REJECTED
    assert answer.deciding_layer is Layer.STATE
    assert answer.action is None
    assert Note(NoteCode.PROGRAM_MAY_DIFFER) in answer.notes


def test_neighbor_local_rule_never_appears() -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Denver takes cans")
    _ = world.state_rule(can, AcceptedStatus.ACCEPTED, "Metal cans")

    answer = _answer(world.look_up().execute("aluminum can", "Boulder"))

    assert answer.place == BOULDER
    assert [s.quote for s in answer.layers] == ["Metal cans"]
    assert all(s.place.slug != "denver-co-us" for s in answer.layers)


def _denver_can() -> _World:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Aluminum cans")
    _ = world.state_rule(can, AcceptedStatus.ACCEPTED, "Metal cans")
    return world


def test_unknown_provider_answers_from_state_and_local_with_note() -> None:
    world = _denver_can()

    with_provider = _answer(
        world.look_up().execute("aluminum can", "Denver", "Acme Hauling")
    )
    without = _answer(world.look_up().execute("aluminum can", "Denver"))

    assert with_provider == without
    assert with_provider.deciding_layer is Layer.LOCAL
    assert [s.layer for s in with_provider.layers] == [Layer.LOCAL, Layer.STATE]
    assert Note(NoteCode.HAULER_MAY_DIFFER) in with_provider.notes


def test_no_provider_answers_with_note() -> None:
    answer = _answer(_denver_can().look_up().execute("aluminum can", "Denver"))

    assert answer.notes == (Note(NoteCode.HAULER_MAY_DIFFER),)


def test_city_with_neither_its_place_nor_its_state_stored_is_no_evidence() -> (
    None
):
    world = dataclasses.replace(_world(), places=MemJurisdictionRepo())
    _ = world.material("aluminum-can", "aluminum can")

    result = world.look_up().execute("aluminum can", "Boulder")

    assert result.outcome == NoEvaluation(reason=NoEvaluationReason.NO_EVIDENCE)


# -- unserved requests (Task 8.3) ----------------------------------------------


def _recorded(
    item: str, location: str | None, reason: UnservedReason
) -> list[UnservedRequest]:
    return [UnservedRequest(item, location, reason, NOW)]


def test_unknown_item_is_recorded_as_unknown_item() -> None:
    world = _world()
    foil = world.material("aluminum-foil", "aluminum foil")
    _ = world.denver_rule(foil, AcceptedStatus.ACCEPTED, "Foil")

    _ = world.look_up().execute("tinfoyl", "Denver")

    assert world.unserved.records == _recorded(
        "tinfoyl", "Denver, CO", UnservedReason.UNKNOWN_ITEM
    )


def test_item_no_layer_covers_is_recorded_as_uncovered_item() -> None:
    world = dataclasses.replace(_world(), places=MemJurisdictionRepo())
    _ = world.material("aluminum-can", "aluminum can")

    _ = world.look_up().execute("aluminum can", "Boulder")

    assert world.unserved.records == _recorded(
        "aluminum can", "Boulder, CO", UnservedReason.UNCOVERED_ITEM
    )


def test_location_outside_colorado_is_recorded_as_unsupported_location() -> (
    None
):
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Aluminum cans")

    _ = world.look_up().execute("aluminum can", "1100 Congress Ave, Austin")

    assert world.unserved.records == _recorded(
        "aluminum can", None, UnservedReason.UNSUPPORTED_LOCATION
    )


def test_uncovered_qualifier_is_recorded_as_uncovered_qualifier() -> None:
    world = _world()
    cardboard = world.material("cardboard-box", "cardboard box", "shipping box")
    paper = world.material("paper", "mixed paper")
    _ = world.denver_rule(cardboard, AcceptedStatus.ACCEPTED, "Cardboard boxes")
    _ = _qualified(world, paper, "wet or greasy", "Wet or greasy paper: trash")

    _ = world.look_up().execute("wet shipping box", "80202")

    assert world.unserved.records == _recorded(
        "wet shipping box",
        "Denver, CO 80202",
        UnservedReason.UNCOVERED_QUALIFIER,
    )


def test_status_not_stated_is_recorded_as_status_not_stated() -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.denver_rule(
        can, AcceptedStatus.UNKNOWN, "Aluminum cans", Disposition.UNKNOWN
    )
    _ = world.state_rule(can, AcceptedStatus.UNKNOWN, "Metal cans")

    _ = world.look_up().execute("aluminum can", "Denver")

    assert world.unserved.records == _recorded(
        "aluminum can", "Denver, CO", UnservedReason.STATUS_NOT_STATED
    )


def test_incomplete_answer_is_recorded_as_incomplete_answer() -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    unheld = make_source_document(jurisdiction_id=world.denver.id)
    world.rules.save(
        make_rule(
            jurisdiction_id=world.denver.id,
            material_id=can.id,
            source_document_id=unheld.id,
            accepted_status=AcceptedStatus.ACCEPTED,
            source_quote="Aluminum cans",
        )
    )

    result = world.look_up().execute("aluminum can", "Denver")

    assert result.outcome == NoEvaluation(
        reason=NoEvaluationReason.INCOMPLETE_ANSWER
    )
    assert world.unserved.records == _recorded(
        "aluminum can", "Denver, CO", UnservedReason.INCOMPLETE_ANSWER
    )


def test_partly_unserved_request_is_recorded() -> None:
    world = _world()
    jar = world.material("glass-jar", "glass jar")
    can = world.material("steel-can", "steel can")
    _ = world.denver_rule(jar, AcceptedStatus.ACCEPTED, "Glass jars")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Steel cans and lids")

    _ = world.look_up().execute("chipped glass jar", "Denver")

    assert world.unserved.records == _recorded(
        "chipped glass jar", "Denver, CO", UnservedReason.PARTLY_UNSERVED
    )


def test_repeated_unknown_item_is_recorded_twice() -> None:
    world = _world()
    foil = world.material("aluminum-foil", "aluminum foil")
    _ = world.denver_rule(foil, AcceptedStatus.ACCEPTED, "Foil")
    lookup = world.look_up()

    _ = lookup.execute("tinfoyl", "Denver")
    _ = lookup.execute("tinfoyl", "Denver")

    assert world.unserved.records == 2 * _recorded(
        "tinfoyl", "Denver, CO", UnservedReason.UNKNOWN_ITEM
    )


def test_served_answers_and_candidates_are_not_recorded() -> None:
    world = _world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.denver_rule(can, AcceptedStatus.ACCEPTED, "Aluminum cans")

    _ = world.look_up().execute("aluminum can", "Denver")
    _ = world.look_up().execute("aluminum can", "80012")

    assert world.unserved.records == []


def test_a_borrowed_step_is_answered_with_its_page() -> None:
    world = _world()
    jar = world.material("glass-jar", "glass jar")
    rule = world.denver_rule(jar, AcceptedStatus.ACCEPTED, "Glass jars")
    faq = make_source_document(
        jurisdiction_id=world.denver.id,
        url="https://denvergov.org/faq",
        title="Denver FAQ",
    )
    world.sources.save(faq)
    world.rules.save(
        dataclasses.replace(
            rule,
            preparation_steps=("Rinse it.", "Empty it."),
            step_sources=(StepSource("Empty it.", faq.id),),
        )
    )

    answer = _answer(world.look_up().execute("glass jar", "Denver"))

    assert answer.action is not None
    assert answer.action.step_sources == (
        StepCitation("Empty it.", SourceRef(faq.title, faq.url)),
    )
