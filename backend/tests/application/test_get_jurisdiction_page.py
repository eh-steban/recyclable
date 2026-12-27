"""Full-wire syrupy golden for GetJurisdictionPage.execute().

Asserts the entire JurisdictionPageWire over a deterministic-UUID fixture
that includes a superseded rule, pinning INV-AUTH-002: the superseded rule
must be absent from the output.

Also exercises the empty-CitationWire branch (glass rule whose
source_document_id has no matching SourceDocument in the repo).
"""

import uuid
from datetime import date

import pytest
from syrupy.assertion import SnapshotAssertion

from src.api.mappers.pages_to_wire import jurisdiction_page_to_wire
from src.application.get_jurisdiction_page import GetJurisdictionPage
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
from src.domain.retrieval.layered_answer import AnswerStatus, Layer
from tests.utils.builders import (
    make_jurisdiction,
    make_material,
    make_rule,
    make_source_document,
)
from tests.utils.builders.lookup_world import LookupWorld, make_lookup_world
from tests.utils.fakes.catch_all_repo import MemCatchAllRepo
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.material_alias_search import MemMaterialAliasSearch
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.source_repo import MemSourceRepo

# ---------------------------------------------------------------------------
# Sentinel UUIDs -- fixed so model_dump() is byte-stable across seeds.
# ---------------------------------------------------------------------------

_JID = JurisdictionId(uuid.UUID("00000000-0000-0000-0000-000000000001"))
_MID_CARDBOARD = MaterialId(uuid.UUID("00000000-0000-0000-0000-000000000002"))
_MID_GLASS = MaterialId(uuid.UUID("00000000-0000-0000-0000-000000000003"))
_SID_CARDBOARD = SourceId(uuid.UUID("00000000-0000-0000-0000-000000000010"))
# _SID_GLASS is intentionally NOT saved in the source repo --
# exercises the empty-CitationWire branch in GetJurisdictionPage.
_SID_GLASS_MISSING = SourceId(uuid.UUID("00000000-0000-0000-0000-000000000011"))
_RID_ACTIVE_CARDBOARD = RuleId(
    uuid.UUID("00000000-0000-0000-0000-000000000020")
)
_RID_ACTIVE_GLASS = RuleId(uuid.UUID("00000000-0000-0000-0000-000000000021"))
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

    cardboard = make_material(
        id=_MID_CARDBOARD,
        slug="cardboard",
        canonical_name="Cardboard",
    )
    glass = make_material(
        id=_MID_GLASS,
        slug="glass-bottles",
        canonical_name="Glass Bottles",
    )

    source_cardboard = make_source_document(
        id=_SID_CARDBOARD,
        jurisdiction_id=_JID,
        url="https://denvergov.org/recycling/accepted",
        title="Denver Accepted-for-Recycling",
    )

    active_cardboard = make_rule(
        id=_RID_ACTIVE_CARDBOARD,
        jurisdiction_id=_JID,
        material_id=_MID_CARDBOARD,
        source_document_id=_SID_CARDBOARD,
        disposition=Disposition.CURBSIDE_RECYCLE,
        accepted_status=AcceptedStatus.ACCEPTED,
        source_quote="Cardboard is accepted curbside when flattened.",
        preparation_steps=("Flatten the box",),
    )
    active_glass = make_rule(
        id=_RID_ACTIVE_GLASS,
        jurisdiction_id=_JID,
        material_id=_MID_GLASS,
        source_document_id=_SID_GLASS_MISSING,
        disposition=Disposition.DROPOFF,
        accepted_status=AcceptedStatus.CONDITIONAL,
        source_quote="Glass bottles must be dropped off at a collection site.",
    )
    # Superseded rule: visibly different disposition/status/quote so any
    # regression that leaked it would change the golden (INV-AUTH-002).
    superseded_cardboard = make_rule(
        id=_RID_SUPERSEDED,
        jurisdiction_id=_JID,
        material_id=_MID_CARDBOARD,
        source_document_id=_SID_CARDBOARD,
        disposition=Disposition.LANDFILL,
        accepted_status=AcceptedStatus.REJECTED,
        source_quote="Old rule: cardboard is not recyclable -- landfill only.",
        superseded_by=_RID_ACTIVE_CARDBOARD,
    )

    mem_jurisdiction_repo.save(jurisdiction)

    mem_material_repo.save(cardboard)
    mem_material_repo.save(glass)

    mem_rule_repo.save(active_cardboard)
    mem_rule_repo.save(active_glass)
    mem_rule_repo.save(superseded_cardboard)

    mem_source_repo.save(source_cardboard)
    # source for glass intentionally NOT saved -- empty-CitationWire branch.

    return (
        mem_jurisdiction_repo,
        mem_material_repo,
        mem_rule_repo,
        mem_source_repo,
    )


class TestGetJurisdictionPageGolden:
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
        use_case = GetJurisdictionPage(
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

        page = use_case.execute("denver-co-us")
        assert page is not None

        assert jurisdiction_page_to_wire(page).model_dump() == snapshot(
            name="jurisdiction_page_wire"
        )


def _rows(world: LookupWorld) -> list[tuple[str, str, str, Layer | None]]:
    page = world.jurisdiction_page().execute("denver-co-us")
    assert page is not None
    return [
        (m.slug, m.accepted_status, m.status, m.deciding_layer)
        for m in jurisdiction_page_to_wire(page).materials
    ]


def test_row_status_comes_from_layer_selection() -> None:
    world = make_lookup_world()
    bag = world.material("plastic-bag", "plastic bag")
    _ = world.rule(
        world.denver_page, bag, AcceptedStatus.REJECTED, "No plastic bags"
    )
    _ = world.rule(
        world.state_list, bag, AcceptedStatus.ACCEPTED, "Plastic film"
    )

    assert _rows(world) == [
        ("plastic-bag", "rejected", AnswerStatus.REJECTED, Layer.LOCAL)
    ]


def test_contradicted_material_lists_conflicted() -> None:
    world = make_lookup_world()
    cup = world.material("coffee-cup", "coffee cup")
    _ = world.rule(
        world.denver_page, cup, AcceptedStatus.ACCEPTED, "Coffee cups"
    )
    _ = world.rule(
        world.state_list, cup, AcceptedStatus.REJECTED, "No coffee cups"
    )

    assert _rows(world) == [
        ("coffee-cup", "accepted", AnswerStatus.CONFLICTED, None)
    ]


def test_material_with_two_qualified_rules_is_listed_once() -> None:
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

    assert [
        (slug, status, layer) for slug, _, status, layer in _rows(world)
    ] == [("cardboard", "unknown", None)]


def test_refused_answer_lists_unknown() -> None:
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

    assert _rows(world) == [("tin-can", "accepted", "unknown", None)]
