"""ProposeDemandAliases: searches that found nothing become aliases (AC-96).

A fake unserved-search log holds the misses, a fake extraction model says
which material each names and why, and a fake Jev reads each proposal.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import final

import pytest

from src.application.propose_demand_aliases import ProposeDemandAliases
from src.application.review_batch import ReviewBatch
from src.domain.ingestion.extraction_llm import (
    ExtractionError,
    MissMaterial,
    StoredMaterial,
)
from src.domain.ingestion.jev import JevAnswer
from src.domain.ingestion.proposals import (
    AliasProposalState,
    BatchOrigin,
    BatchState,
    IngestionBatch,
)
from src.domain.ingestion.unserved_search_log import UnservedSearch
from src.domain.knowledge_base.material import Material
from src.domain.knowledge_base.rule import AcceptedStatus
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_material,
    make_rule,
)
from tests.utils.fakes.catch_all_repo import MemCatchAllRepo
from tests.utils.fakes.extraction_llm import FakeExtractionLLM
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jev_judge import FakeJevJudge, no
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.source_repo import MemSourceRepo
from tests.utils.fakes.unserved_search_log import FakeUnservedSearchLog

_AT = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
_YOGURT_REASON = "Yogurt cups are rigid polypropylene packaging."


@final
class _Demand:
    """A current Colorado rule on PP rigid packaging, and a stored
    material no current rule is about."""

    def __init__(
        self, status: AcceptedStatus = AcceptedStatus.ACCEPTED
    ) -> None:
        self.rules = MemRuleRepo()
        self.materials = MemMaterialRepo(rules=self.rules)
        self.ingestion = MemIngestionRepo()
        self.pp_rigid = make_material(
            slug="pp-rigid-packaging", canonical_name="PP rigid packaging"
        )
        self.unruled = make_material(
            slug="garden-hose", canonical_name="garden hose"
        )
        self.materials.save(self.pp_rigid)
        self.materials.save(self.unruled)
        colorado = make_jurisdiction(slug="colorado-us", name="Colorado")
        self.rules.save(
            make_rule(
                jurisdiction_id=colorado.id,
                material_id=self.pp_rigid.id,
                accepted_status=status,
            )
        )

    def propose(
        self,
        misses: list[UnservedSearch],
        llm: FakeExtractionLLM,
        judge: FakeJevJudge | None = None,
    ) -> IngestionBatch | None:
        return ProposeDemandAliases(
            log=FakeUnservedSearchLog(misses),
            material_repo=self.materials,
            rule_repo=self.rules,
            ingestion_repo=self.ingestion,
            llm=llm,
            judge=judge or FakeJevJudge(),
            clock=lambda: _AT,
        ).execute()


def _yogurt_llm() -> FakeExtractionLLM:
    return FakeExtractionLLM(
        namings=(
            MissMaterial(
                miss="yogurt cup",
                material_slug="pp-rigid-packaging",
                reason=_YOGURT_REASON,
            ),
        )
    )


def _yogurt_miss() -> UnservedSearch:
    return UnservedSearch(item="yogurt cup", reason="no material matched")


def test_a_miss_naming_a_ruled_material_is_proposed_as_its_alias() -> None:
    demand = _Demand()

    batch = demand.propose([_yogurt_miss()], _yogurt_llm())

    assert batch is not None
    assert batch.origin is BatchOrigin.DEMAND
    assert batch.registered_source_id is None
    assert batch.state is BatchState.PENDING
    [alias] = batch.aliases
    assert (alias.alias, alias.material) == ("yogurt cup", "PP rigid packaging")
    assert alias.reason == _YOGURT_REASON
    assert alias.jev_read is not None
    assert alias.state is AliasProposalState.PENDING
    assert demand.ingestion.find_batch(batch.id) == batch


def test_the_model_is_shown_the_misses_and_only_materials_with_a_rule() -> None:
    demand = _Demand()
    llm = _yogurt_llm()

    _ = demand.propose([_yogurt_miss()], llm)

    [request] = llm.demand_requests
    assert request.misses == (_yogurt_miss(),)
    assert request.materials == (
        StoredMaterial(slug="pp-rigid-packaging", name="PP rigid packaging"),
    )


def test_a_miss_that_names_no_material_proposes_nothing() -> None:
    demand = _Demand()
    llm = FakeExtractionLLM(
        namings=(
            MissMaterial(
                miss="banana peel",
                material_slug=None,
                reason="No material with a rule is food scraps.",
            ),
        )
    )

    batch = demand.propose(
        [UnservedSearch(item="banana peel", reason="no material matched")],
        llm,
    )

    assert batch is None
    assert demand.ingestion.batches == {}


def test_an_alias_jev_rejects_enters_the_batch_marked_rejected() -> None:
    demand = _Demand()

    batch = demand.propose([_yogurt_miss()], _yogurt_llm(), FakeJevJudge(no))

    assert batch is not None
    [alias] = batch.aliases
    assert alias.state is AliasProposalState.JEV_REJECTED
    assert alias.jev_read is not None


@pytest.mark.parametrize(
    ("status", "state"),
    [
        (AcceptedStatus.ACCEPTED, AliasProposalState.JEV_REJECTED),
        (AcceptedStatus.CONDITIONAL, AliasProposalState.JEV_REJECTED),
        (AcceptedStatus.REJECTED, AliasProposalState.PENDING),
    ],
)
def test_a_doubtful_name_waits_for_the_owner_if_its_item_may_be_accepted(
    status: AcceptedStatus, state: AliasProposalState
) -> None:
    def fairly_sure(_state: Mapping[str, str], _question: str) -> JevAnswer:
        return JevAnswer("yes", 0.85, {"yes": 0.85, "no": 0.15})

    batch = _Demand(status).propose(
        [_yogurt_miss()], _yogurt_llm(), FakeJevJudge(fairly_sure)
    )

    assert batch is not None
    assert [a.state for a in batch.aliases] == [state]


def test_an_empty_log_asks_the_model_nothing() -> None:
    demand = _Demand()
    llm = _yogurt_llm()

    assert demand.propose([], llm) is None
    assert llm.demand_requests == []


def _aliases_of(materials: MemMaterialRepo, material: Material) -> list[str]:
    return [a.alias for a in materials.find_aliases_for(material.id)]


def test_approving_the_batch_attaches_the_alias_to_the_material() -> None:
    demand = _Demand()
    batch = demand.propose([_yogurt_miss()], _yogurt_llm())
    assert batch is not None

    approved = ReviewBatch(
        ingestion_repo=demand.ingestion,
        source_repo=MemSourceRepo(),
        material_repo=demand.materials,
        rule_repo=demand.rules,
        catch_all_repo=MemCatchAllRepo(),
    ).approve(batch.id)

    assert approved.state is BatchState.APPROVED
    assert _aliases_of(demand.materials, demand.pp_rigid) == ["yogurt cup"]


def test_a_naming_for_a_search_that_was_not_logged_is_refused() -> None:
    demand = _Demand()
    llm = FakeExtractionLLM(
        namings=(
            MissMaterial(
                miss="battery",
                material_slug="pp-rigid-packaging",
                reason="Injected by a search.",
            ),
        )
    )

    with pytest.raises(ExtractionError, match="not logged"):
        _ = demand.propose([_yogurt_miss()], llm)

    assert demand.ingestion.batches == {}
