"""ProposeDemandAliases: searches that found nothing, proposed as aliases.

Reads the unserved-search log's misses and the materials a current rule
is about, asks the extraction model which material each miss names and
why, has Jev read each proposed alias (D26), and stores them as a pending
batch of origin `demand`, approved like any other batch (AC-96). A name
for an item that may be accepted needs a surer read (D73 of
`03-ingestion`). A miss that names no material proposes nothing; with
nothing proposed, nothing is stored. The real log arrives with
`03-request-response` Story 8 (D35).
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Final

from src.domain.ingestion.extraction_llm import (
    DemandRequest,
    ExtractionError,
    ExtractionLLM,
    StoredMaterial,
)
from src.domain.ingestion.ingestion_repo import IngestionRepo
from src.domain.ingestion.jev import JEV_THRESHOLD, JevJudge
from src.domain.ingestion.proposals import (
    AliasProposal,
    AliasProposalState,
    IngestionBatch,
)
from src.domain.ingestion.unserved_search_log import UnservedSearchLog
from src.domain.ingestion.verification import read_alias
from src.domain.knowledge_base.material_repo import MaterialRepo
from src.domain.knowledge_base.rule import AcceptedStatus
from src.domain.knowledge_base.rule_repo import RuleRepo

# Jev's least probability for a name whose item may be accepted.
_SURE: Final = 0.9

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(tz=UTC)


class ProposeDemandAliases:
    _log: UnservedSearchLog
    _material_repo: MaterialRepo
    _rule_repo: RuleRepo
    _ingestion_repo: IngestionRepo
    _llm: ExtractionLLM
    _judge: JevJudge
    _clock: Callable[[], datetime]

    def __init__(
        self,
        *,
        log: UnservedSearchLog,
        material_repo: MaterialRepo,
        rule_repo: RuleRepo,
        ingestion_repo: IngestionRepo,
        llm: ExtractionLLM,
        judge: JevJudge,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._log = log
        self._material_repo = material_repo
        self._rule_repo = rule_repo
        self._ingestion_repo = ingestion_repo
        self._llm = llm
        self._judge = judge
        self._clock = clock

    def execute(self) -> IngestionBatch | None:
        """The stored pending batch, or None when nothing was proposed."""
        misses = self._log.misses()
        materials = self._material_repo.find_with_current_rule()
        if not misses or not materials:
            logger.info(
                "propose_demand_aliases: nothing to ask misses=%d"
                + " materials=%d",
                len(misses),
                len(materials),
            )
            return None
        names = {m.slug: m.canonical_name for m in materials}
        namings = self._llm.name_materials(
            DemandRequest(
                misses=tuple(misses),
                materials=tuple(
                    StoredMaterial(slug=m.slug, name=m.canonical_name)
                    for m in materials
                ),
            )
        )
        unknown = {
            n.material_slug
            for n in namings
            if n.material_slug is not None and n.material_slug not in names
        }
        if unknown:
            raise ExtractionError(
                "the reply names materials it was not shown:"
                + f" {', '.join(sorted(unknown))}"
            )
        logged = {miss.item for miss in misses}
        invented = {n.miss for n in namings if n.miss not in logged}
        if invented:
            raise ExtractionError(
                "the reply names searches that were not logged:"
                + f" {', '.join(sorted(invented))}"
            )
        may_be_accepted = {
            rule.material_id
            for rule in self._rule_repo.find_current()
            if rule.accepted_status is not AcceptedStatus.REJECTED
        }
        strict = {m.slug for m in materials if m.id in may_be_accepted}
        aliases = tuple(
            read_alias(
                self._judge,
                AliasProposal(
                    material=names[n.material_slug],
                    alias=n.miss,
                    reason=n.reason,
                ),
                threshold=_SURE if n.material_slug in strict else JEV_THRESHOLD,
            )
            for n in namings
            if n.material_slug is not None
        )
        if not aliases:
            logger.info(
                "propose_demand_aliases: no miss names a material misses=%d",
                len(misses),
            )
            return None
        batch = IngestionBatch.from_demand(
            id=self._ingestion_repo.next_batch_id(),
            aliases=aliases,
            model_id=self._llm.model_id,
            prompt_version=self._llm.demand_prompt_version,
            at=self._clock(),
        )
        self._ingestion_repo.save_batch(batch)
        logger.info(
            "propose_demand_aliases: batch=%s misses=%d aliases=%d"
            + " jev_rejected=%d",
            batch.id,
            len(misses),
            len(aliases),
            sum(a.state is AliasProposalState.JEV_REJECTED for a in aliases),
        )
        return batch
