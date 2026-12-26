"""ReadBatches: the batches the admin page lists and opens.

A batch is read with its source's address and place, and its rules with
the failed ones first (AC-54, AC-55); dropped rules stay in their own
list (AC-56).
"""

import logging
from dataclasses import dataclass, replace

from src.domain.ingestion.batch_changes import BatchChanges
from src.domain.ingestion.ingestion_repo import IngestionRepo
from src.domain.ingestion.proposals import (
    BatchOrigin,
    IngestionBatch,
    IngestionBatchId,
    RuleProposal,
    RuleProposalState,
    RunState,
)
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo
from src.domain.knowledge_base.material_repo import MaterialRepo

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class BatchSource:
    url: str
    place: str


@dataclass(frozen=True, slots=True)
class BatchReview:
    batch: IngestionBatch
    # None for a batch from demand, which has no source.
    source: BatchSource | None
    # None in the list, and for a batch with nothing to compare it with.
    changes: BatchChanges | None = None

    @property
    def rules_failed_first(self) -> tuple[RuleProposal, ...]:
        rules = self.batch.rules
        return tuple(
            [r for r in rules if r.state is RuleProposalState.FAILED]
            + [r for r in rules if r.state is not RuleProposalState.FAILED]
        )


class ReadBatches:
    _ingestion_repo: IngestionRepo
    _jurisdiction_repo: JurisdictionRepo
    _material_repo: MaterialRepo

    def __init__(
        self,
        *,
        ingestion_repo: IngestionRepo,
        jurisdiction_repo: JurisdictionRepo,
        material_repo: MaterialRepo,
    ) -> None:
        self._ingestion_repo = ingestion_repo
        self._jurisdiction_repo = jurisdiction_repo
        self._material_repo = material_repo

    def all(self) -> list[BatchReview]:
        batches = self._ingestion_repo.find_batches()
        logger.debug("read_batches: listed=%d", len(batches))
        return [self._review(batch) for batch in batches]

    def get(self, batch_id: IngestionBatchId) -> BatchReview | None:
        batch = self._ingestion_repo.find_batch(batch_id)
        if batch is None:
            return None
        return replace(self._review(batch), changes=self._changes(batch))

    def _changes(self, batch: IngestionBatch) -> BatchChanges | None:
        if (
            batch.origin is not BatchOrigin.SOURCE
            or batch.run_state is not RunState.FINISHED
        ):
            return None
        previous = self._ingestion_repo.find_previous_batch(batch)
        if previous is None:
            return None
        stored = self._material_repo.find_aliases_of(
            [m.id for m in self._material_repo.all_materials()]
        )
        return BatchChanges.between(
            previous, batch, [a.alias for a in stored if a.analogy]
        )

    def _review(self, batch: IngestionBatch) -> BatchReview:
        if batch.registered_source_id is None:
            return BatchReview(batch=batch, source=None)
        registered = self._ingestion_repo.find_registered_source(
            batch.registered_source_id
        )
        if registered is None:
            return BatchReview(batch=batch, source=None)
        place = self._jurisdiction_repo.find_by_id(registered.jurisdiction_id)
        return BatchReview(
            batch=batch,
            source=BatchSource(
                url=registered.url,
                place=place.name if place is not None else "",
            ),
        )
