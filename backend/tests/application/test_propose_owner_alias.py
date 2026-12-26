"""ProposeOwnerAlias: the owner proposes one alias on a stored material as
a pending demand batch, with no model call (D73)."""

from datetime import UTC, datetime

import pytest

from src.application.propose_owner_alias import ProposeOwnerAlias
from src.application.review_batch import ReviewBatch
from src.domain.exceptions import EntityNotFoundError
from src.domain.ingestion.proposals import (
    OWNER_ALIAS_PROMPT_VERSION,
    OWNER_MODEL_ID,
    AliasProposalState,
    BatchOrigin,
    BatchState,
)
from src.domain.knowledge_base.material import MaterialAlias
from tests.utils.builders.knowledge_base import make_material
from tests.utils.fakes.catch_all_repo import MemCatchAllRepo
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.source_repo import MemSourceRepo

_AT = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def _propose(
    materials: MemMaterialRepo, ingestion: MemIngestionRepo
) -> ProposeOwnerAlias:
    return ProposeOwnerAlias(
        material_repo=materials, ingestion_repo=ingestion, clock=lambda: _AT
    )


def test_proposes_one_pending_alias_on_the_stored_material() -> None:
    materials, ingestion = MemMaterialRepo(), MemIngestionRepo()
    pizza = make_material(slug="pizza-box", canonical_name="pizza box")
    materials.save(pizza)

    batch = _propose(materials, ingestion).execute(
        "pizza-box", "soiled gift box", "cut out the soiled part, as pizza"
    )

    assert ingestion.find_batch(batch.id) == batch
    assert batch.origin is BatchOrigin.DEMAND
    assert batch.state is BatchState.PENDING
    assert batch.model_id == OWNER_MODEL_ID == "owner"
    assert batch.prompt_version == OWNER_ALIAS_PROMPT_VERSION == "owner_alias"
    [alias] = batch.aliases
    assert (alias.material, alias.alias, alias.reason) == (
        "pizza box",
        "soiled gift box",
        "cut out the soiled part, as pizza",
    )
    assert alias.state is AliasProposalState.PENDING
    assert alias.jev_read is None


def test_unknown_material_slug_stores_nothing() -> None:
    materials, ingestion = MemMaterialRepo(), MemIngestionRepo()

    with pytest.raises(EntityNotFoundError, match="pizza-box"):
        _ = _propose(materials, ingestion).execute(
            "pizza-box", "soiled gift box", "as pizza"
        )

    assert ingestion.find_batches() == []


@pytest.mark.parametrize(
    ("alias", "reason"), [("  ", "as pizza"), ("soiled gift box", "")]
)
def test_blank_alias_or_reason_stores_nothing(alias: str, reason: str) -> None:
    materials, ingestion = MemMaterialRepo(), MemIngestionRepo()
    materials.save(make_material(slug="pizza-box"))

    with pytest.raises(ValueError, match="blank"):
        _ = _propose(materials, ingestion).execute("pizza-box", alias, reason)

    assert ingestion.find_batches() == []


def test_approved_as_analogy_writes_a_marked_alias() -> None:
    materials, ingestion = MemMaterialRepo(), MemIngestionRepo()
    pizza = make_material(slug="pizza-box", canonical_name="pizza box")
    materials.save(pizza)
    batch = _propose(materials, ingestion).execute(
        "pizza-box", "soiled gift box", "as pizza"
    )

    _ = ReviewBatch(
        ingestion_repo=ingestion,
        source_repo=MemSourceRepo(),
        material_repo=materials,
        rule_repo=MemRuleRepo(),
        catch_all_repo=MemCatchAllRepo(),
    ).approve(batch.id, analogies=(batch.aliases[0].id,))

    assert materials.find_aliases_for(pizza.id) == [
        MaterialAlias(
            pizza.id,
            "soiled gift box",
            proposal_id=batch.aliases[0].id,
            analogy=True,
        )
    ]
