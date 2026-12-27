"""Full-wire syrupy golden for GetMaterialPage.execute().

Asserts the entire MaterialPageWire over a deterministic-UUID fixture
that includes a superseded rule, pinning INV-AUTH-002: the superseded rule
must be absent from the output.

The active rule carries non-trivial preparation_steps, exceptions, and
warnings so those lists are non-empty in the golden.
"""

import logging
import uuid
from datetime import UTC, date, datetime

import pytest
from syrupy.assertion import SnapshotAssertion

from src.api.mappers.item_answer_to_wire import item_answer_to_wire
from src.api.mappers.pages_to_wire import material_page_to_wire
from src.api.schemas.item_answer import AnswerWire, LookupCandidatesWire
from src.api.schemas.jurisdiction_page import MaterialPageWire
from src.application.answer_cache import AnswerCache
from src.application.get_material_page import GetMaterialPage
from src.domain.ingestion.proposals import IngestionBatch, RunState
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import MaterialId
from src.domain.knowledge_base.material_normalizer import (
    MaterialNormalizerService,
)
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Disposition,
    RuleId,
)
from src.domain.knowledge_base.source import SourceId
from src.domain.retrieval.layered_answer import DateLabel, Layer
from tests.utils.builders import (
    make_jurisdiction,
    make_material,
    make_rule,
    make_source_document,
)
from tests.utils.builders.lookup_world import (
    LookupWorld,
    make_lookup_world,
    make_stocked_lookup_world,
)
from tests.utils.fakes.catch_all_repo import MemCatchAllRepo
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.material_alias_search import MemMaterialAliasSearch
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.source_repo import MemSourceRepo

# ---------------------------------------------------------------------------
# Sentinel UUIDs -- fixed so model_dump() is byte-stable across seeds.
# ---------------------------------------------------------------------------

_JID = JurisdictionId(uuid.UUID("00000000-0000-0000-0000-000000000001"))
_MID = MaterialId(uuid.UUID("00000000-0000-0000-0000-000000000002"))
_SID = SourceId(uuid.UUID("00000000-0000-0000-0000-000000000010"))
_RID_ACTIVE = RuleId(uuid.UUID("00000000-0000-0000-0000-000000000020"))
_RID_SUPERSEDED = RuleId(uuid.UUID("00000000-0000-0000-0000-000000000030"))


@pytest.fixture()
def seeded_repos(
    mem_jurisdiction_repo: MemJurisdictionRepo,
    mem_material_repo: MemMaterialRepo,
    mem_rule_repo: MemRuleRepo,
    mem_source_repo: MemSourceRepo,
) -> tuple[
    MemJurisdictionRepo,
    MemMaterialRepo,
    MemRuleRepo,
    MemSourceRepo,
]:
    jurisdiction = make_jurisdiction(
        id=_JID,
        name="City and County of Denver",
        slug="denver-co-us",
    )
    material = make_material(
        id=_MID,
        slug="cardboard",
        canonical_name="Cardboard",
    )
    source = make_source_document(
        id=_SID,
        jurisdiction_id=_JID,
        url="https://denvergov.org/recycling/accepted",
        title="Denver Accepted-for-Recycling",
        fetched_at=datetime(2026, 11, 2, tzinfo=UTC),
    )
    active_rule = make_rule(
        id=_RID_ACTIVE,
        jurisdiction_id=_JID,
        material_id=_MID,
        source_document_id=_SID,
        disposition=Disposition.CURBSIDE_RECYCLE,
        accepted_status=AcceptedStatus.ACCEPTED,
        source_quote="Cardboard is accepted curbside when flattened.",
        preparation_steps=("Flatten the box", "Remove tape and staples"),
        exceptions=("Waxed cardboard is not accepted",),
        warnings=("Keep dry -- wet cardboard goes to landfill",),
    )
    superseded_rule = make_rule(
        id=_RID_SUPERSEDED,
        jurisdiction_id=_JID,
        material_id=_MID,
        source_document_id=_SID,
        disposition=Disposition.LANDFILL,
        accepted_status=AcceptedStatus.REJECTED,
        source_quote="Old rule: cardboard is not recyclable -- landfill only.",
        superseded_by=_RID_ACTIVE,
    )

    mem_jurisdiction_repo.save(jurisdiction)
    mem_material_repo.save(material)

    # Superseded first: if find_for's filter broke, dict iteration order
    # would yield superseded_rule before active_rule, stable-sort preserves
    # that order (both have effective_from=None), and rules[0] would be the
    # superseded rule -- changing the amber.
    mem_rule_repo.save(superseded_rule)
    mem_rule_repo.save(active_rule)

    mem_source_repo.save(source)

    return (
        mem_jurisdiction_repo,
        mem_material_repo,
        mem_rule_repo,
        mem_source_repo,
    )


class TestGetMaterialPageGolden:
    def test_golden(
        self,
        seeded_repos: tuple[
            MemJurisdictionRepo,
            MemMaterialRepo,
            MemRuleRepo,
            MemSourceRepo,
        ],
        snapshot: SnapshotAssertion,
    ) -> None:
        jurisdiction_repo, material_repo, rule_repo, source_repo = seeded_repos
        use_case = GetMaterialPage(
            jurisdiction_repo=jurisdiction_repo,
            material_repo=material_repo,
            rule_repo=rule_repo,
            source_repo=source_repo,
            catch_all_repo=MemCatchAllRepo(),
            material_normalizer=MaterialNormalizerService(
                alias_search=MemMaterialAliasSearch([]),
                material_lookup=material_repo,
            ),
            today=lambda: date(2026, 12, 14),
        )

        page = use_case.execute("denver-co-us", "cardboard")
        assert page is not None

        assert material_page_to_wire(page).model_dump() == snapshot(
            name="material_page_wire"
        )


def _page(world: LookupWorld, material_slug: str) -> MaterialPageWire:
    page = world.material_page().execute("denver-co-us", material_slug)
    assert page is not None
    return material_page_to_wire(page)


def test_page_shows_state_layer_with_quote_source_and_date() -> None:
    world = make_lookup_world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.rule(
        world.denver_page, can, AcceptedStatus.ACCEPTED, "Aluminum cans"
    )
    _ = world.rule(
        world.state_list, can, AcceptedStatus.ACCEPTED, "Metal containers"
    )

    page = _page(world, "aluminum-can")

    assert page.deciding_layer is Layer.LOCAL
    assert [
        (s.layer, s.quote, s.source.title, s.date_label, s.date)
        for s in page.layers
    ] == [
        (
            Layer.LOCAL,
            "Aluminum cans",
            "Denver Recycles",
            DateLabel.VERIFIED_ON,
            date(2026, 11, 2),
        ),
        (
            Layer.STATE,
            "Metal containers",
            "Statewide Recyclable Materials List",
            DateLabel.VERIFIED_ON,
            date(2026, 10, 1),
        ),
    ]


def test_state_layer_matches_category_by_its_example_alias() -> None:
    world = make_lookup_world()
    can = world.material("aluminum-can", "aluminum can")
    metal = world.material("metal-containers", "Metal cans", "aluminum can")
    _ = world.rule(
        world.denver_page, can, AcceptedStatus.ACCEPTED, "Aluminum cans"
    )
    _ = world.rule(
        world.state_list, metal, AcceptedStatus.ACCEPTED, "Metal cans"
    )

    page = _page(world, "aluminum-can")

    assert [
        (s.layer, s.material.slug if s.material else None) for s in page.layers
    ] == [
        (Layer.LOCAL, "aluminum-can"),
        (Layer.STATE, "metal-containers"),
    ]


@pytest.mark.parametrize(
    ("material_slug", "item"),
    [
        ("pizza-box", "pizza box"),
        ("glass-jar", "glass jar"),
        ("aluminum-can", "aluminum can"),
        ("plastic-bag", "plastic grocery bag"),
        ("cereal-box", "cereal box"),
    ],
)
def test_page_and_lookup_share_deciding_layer_and_disposition(
    material_slug: str, item: str
) -> None:
    world = make_stocked_lookup_world()
    with world.look_up(AnswerCache()) as look_up:
        lookup = item_answer_to_wire(look_up.execute(item, "Denver"))

    page = _page(world, material_slug)

    assert isinstance(lookup, AnswerWire), lookup
    assert page.status == lookup.status
    assert page.deciding_layer == lookup.deciding_layer
    assert page.layers == lookup.layers


def test_replaced_rule_never_appears() -> None:
    world = make_lookup_world()
    can = world.material("aluminum-can", "aluminum can")
    for page, old_quote, new_quote in (
        (world.denver_page, "Cans: no", "Aluminum cans"),
        (world.state_list, "Old state line", "Metal containers"),
    ):
        old = world.rule(page, can, AcceptedStatus.REJECTED, old_quote)
        world.rules.replace(
            old.id,
            make_rule(
                jurisdiction_id=page.jurisdiction_id,
                material_id=can.id,
                source_document_id=page.id,
                source_quote=new_quote,
            ),
        )

    page = _page(world, "aluminum-can")

    assert [s.quote for s in page.layers] == [
        "Aluminum cans",
        "Metal containers",
    ]
    assert page.rule.accepted_status == "accepted"


def test_page_builds_with_worker_down() -> None:
    world = make_lookup_world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.rule(
        world.denver_page, can, AcceptedStatus.ACCEPTED, "Aluminum cans"
    )
    _ = world.rule(
        world.state_list, can, AcceptedStatus.ACCEPTED, "Metal containers"
    )
    ingestion = MemIngestionRepo()
    waiting = IngestionBatch.start_from_source(
        id=ingestion.next_batch_id(),
        registered_source_id=ingestion.next_registered_source_id(),
        model_id="claude-sonnet",
        prompt_version="extract_rules_v2",
        started_at=datetime(2026, 12, 14, tzinfo=UTC),
    ).wait()
    ingestion.save_batch(waiting)

    page = _page(world, "aluminum-can")

    assert waiting.run_state is RunState.WAITING
    assert [(s.layer, s.quote) for s in page.layers] == [
        (Layer.LOCAL, "Aluminum cans"),
        (Layer.STATE, "Metal containers"),
    ]


def test_name_matching_two_state_materials_states_no_state_layer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = make_lookup_world()
    soup = world.material("soup-can", "soup can")
    metal = world.material("metal-cans", "Metal cans", "soup can")
    steel = world.material("steel-containers", "Steel containers", "soup can")
    _ = world.rule(world.denver_page, soup, AcceptedStatus.ACCEPTED, "Cans")
    for category in (metal, steel):
        _ = world.rule(
            world.state_list, category, AcceptedStatus.ACCEPTED, "Metal"
        )

    with caplog.at_level(logging.WARNING):
        page = _page(world, "soup-can")

    assert [s.layer for s in page.layers] == [Layer.LOCAL]
    assert "soup-can" in caplog.text


def test_refused_answer_shows_no_layers() -> None:
    world = make_lookup_world()
    tin = world.material("tin-can", "tin can")
    world.rules.save(
        make_rule(
            jurisdiction_id=world.denver.id,
            material_id=tin.id,
            accepted_status=AcceptedStatus.ACCEPTED,
            source_quote="Tin cans",
        )
    )

    page = _page(world, "tin-can")

    assert page.status == "unknown"
    assert page.deciding_layer is None
    assert page.layers == []


def test_qualified_only_material_states_no_single_answer() -> None:
    world = make_lookup_world()
    box = world.material("cardboard", "cardboard")
    for qualifier, status in (
        ("wet", AcceptedStatus.REJECTED),
        ("dry", AcceptedStatus.ACCEPTED),
    ):
        world.rules.save(
            make_rule(
                jurisdiction_id=world.denver.id,
                material_id=box.id,
                source_document_id=world.denver_page.id,
                accepted_status=status,
                qualifier=qualifier,
                source_quote=f"{qualifier} cardboard",
            )
        )
    with world.look_up(AnswerCache()) as look_up:
        lookup = item_answer_to_wire(look_up.execute("cardboard", "Denver"))

    page = _page(world, "cardboard")

    assert isinstance(lookup, LookupCandidatesWire), lookup
    assert page.status == "unknown"
    assert page.deciding_layer is None
    assert page.layers == []
