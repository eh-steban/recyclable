"""ProposeOwnerAlias: the owner proposes one alias on a stored material.

The alias is stored as a pending batch of origin `demand`, with no model
call and no Jev read (D73). The owner approves it on the admin page, as
an analogy when it is one (D72), and `export-approved` then keeps it.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from src.domain.exceptions import EntityNotFoundError
from src.domain.ingestion.ingestion_repo import IngestionRepo
from src.domain.ingestion.proposals import (
    OWNER_ALIAS_PROMPT_VERSION,
    OWNER_MODEL_ID,
    AliasProposal,
    IngestionBatch,
)
from src.domain.knowledge_base.material_repo import MaterialRepo

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(tz=UTC)


class ProposeOwnerAlias:
    def __init__(
        self,
        *,
        material_repo: MaterialRepo,
        ingestion_repo: IngestionRepo,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._material_repo: MaterialRepo = material_repo
        self._ingestion_repo: IngestionRepo = ingestion_repo
        self._clock: Callable[[], datetime] = clock

    def execute(
        self, material_slug: str, alias: str, reason: str
    ) -> IngestionBatch:
        """The stored pending batch. Raises ValueError on a blank alias or
        reason and EntityNotFoundError on an unknown slug, storing
        nothing."""
        if not alias.strip() or not reason.strip():
            raise ValueError("the alias and its reason must not be blank")
        material = self._material_repo.find_by_slug(material_slug)
        if material is None:
            raise EntityNotFoundError("Material", material_slug)
        batch = IngestionBatch.from_demand(
            id=self._ingestion_repo.next_batch_id(),
            aliases=(
                AliasProposal(
                    material=material.canonical_name,
                    alias=alias.strip(),
                    reason=reason.strip(),
                ),
            ),
            model_id=OWNER_MODEL_ID,
            prompt_version=OWNER_ALIAS_PROMPT_VERSION,
            at=self._clock(),
        )
        self._ingestion_repo.save_batch(batch)
        logger.info(
            "propose_owner_alias: batch=%s material=%s",
            batch.id,
            material.slug,
        )
        return batch
