"""BorrowStep: a step one page states, for rules another page made (D66).

A city spreads its instructions over pages: one lists glass jars, another
says all containers should be empty. A page's notes reach only its own
rules (D52), so the owner names a line of one page and the class it covers,
and it is added, with that page as its source, to the pending rules the
place's other pages proposed. No model is called. The owner approves the
rules as always; nothing here changes a live rule.
"""

import dataclasses
import logging
from collections.abc import Sequence
from dataclasses import dataclass

from src.domain.exceptions import EntityNotFoundError
from src.domain.ingestion.ingestion_repo import IngestionRepo
from src.domain.ingestion.notes import borrow_step
from src.domain.ingestion.proposals import (
    IngestionBatch,
    IngestionBatchId,
    ProposedStep,
    RuleProposal,
)
from src.domain.knowledge_base.source import SourceDocument
from src.domain.knowledge_base.source_repo import SourceRepo
from src.domain.knowledge_base.taxonomy import kind_of
from src.domain.quote_normalize import normalize, states

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class BorrowedInto:
    """A batch and those of its rules that gained the step."""

    batch_id: IngestionBatchId
    rules: tuple[RuleProposal, ...]


class BorrowStep:
    def __init__(
        self, *, ingestion_repo: IngestionRepo, source_repo: SourceRepo
    ) -> None:
        self._ingestion_repo: IngestionRepo = ingestion_repo
        self._source_repo: SourceRepo = source_repo

    def execute(
        self,
        url: str,
        quote: str,
        covers: Sequence[str],
        unless: str | None = None,
    ) -> list[BorrowedInto]:
        """The batches changed. `covers` names materials or classes
        ("container"); `unless` skips a rule with a step already saying so.

        Raises EntityNotFoundError on a page not stored, and ValueError when
        the page does not say the quote word for word or nothing is covered,
        changing nothing.
        """
        page = self._source_repo.find_by_url(url)
        if page is None:
            raise EntityNotFoundError("SourceDocument", url)
        said = normalize(quote)
        if not states(page.source_text, quote):
            raise ValueError(f"the page does not say {quote!r}")
        kinds = tuple(kind_of(c) for c in covers if c.strip())
        if not kinds:
            raise ValueError("name at least one item the step covers")
        step = ProposedStep(said, said, source_url=page.url)
        changed: list[BorrowedInto] = []
        for other in self._source_repo.find_for_jurisdiction(
            page.jurisdiction_id
        ):
            if other.id == page.id:
                continue
            for batch in self._pending(other):
                rules = tuple(
                    borrow_step(rule, step, kinds, unless)
                    for rule in batch.rules
                )
                gained = tuple(
                    after
                    for before, after in zip(batch.rules, rules, strict=True)
                    if after is not before
                )
                if not gained:
                    continue
                self._ingestion_repo.save_batch(
                    dataclasses.replace(batch, rules=rules)
                )
                changed.append(BorrowedInto(batch.id, gained))
        logger.info(
            "borrow_step: page=%s batches=%d rules=%d",
            page.id,
            len(changed),
            sum(len(c.rules) for c in changed),
        )
        return changed

    def _pending(self, page: SourceDocument) -> list[IngestionBatch]:
        registered = self._ingestion_repo.find_registered_source_by_url(
            page.url
        )
        if registered is None:
            return []
        return self._ingestion_repo.find_pending_batches(registered.id)
