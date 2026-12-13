"""IngestSource: one run on a registered source, ending in a pending batch.

The run reads the source, records what it read on the source document,
asks the model, and saves the batch. Only a run that extracted retires
the source's pending batch (TR-04, INV-OPS-002); a failed run records
itself and leaves it pending. A refused fetch, an unreadable or empty
reading, a document under another place, or a reading that drops what an
approved rule quotes raises before anything is written (TR-02).
Proposals are all it writes; `rules` is never touched (INV-LLM-003), so
the request path stays on the approved rules whatever the run does
(INV-OPS-001).
"""

import dataclasses
import hashlib
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Final

from src.domain.exceptions import (
    CitedSourceTextChangeError,
    DomainError,
    EntityNotFoundError,
    SourceDocumentPlaceConflictError,
)
from src.domain.ingestion.extraction_llm import (
    ExtractionError,
    ExtractionLLM,
    ExtractionRequest,
    place_display_name,
)
from src.domain.ingestion.ingestion_repo import IngestionRepo
from src.domain.ingestion.proposals import IngestionBatch, IngestionBatchId
from src.domain.ingestion.registered_source import RegisteredSource
from src.domain.ingestion.source_fetcher import (
    SourceFetcher,
    SourceReader,
    SourceReading,
    UnreadableSourceError,
)
from src.domain.knowledge_base.jurisdiction import Jurisdiction
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo
from src.domain.knowledge_base.rule_repo import RuleRepo
from src.domain.knowledge_base.source import SourceDocument
from src.domain.knowledge_base.source_repo import SourceRepo
from src.domain.quote_normalize import normalize

logger = logging.getLogger(__name__)

# Hand-registered sources are official pages (D4): 1 = official municipal.
REGISTERED_SOURCE_AUTHORITY: Final = 1


class IngestionRunFailedError(DomainError):
    """The run's extraction failed; the batch is saved as a failed run."""

    batch_id: IngestionBatchId

    def __init__(self, batch_id: IngestionBatchId, reason: str) -> None:
        self.batch_id = batch_id
        super().__init__(f"ingestion run {batch_id} failed: {reason}")


def _now() -> datetime:
    return datetime.now(tz=UTC)


class IngestSource:
    _ingestion_repo: IngestionRepo
    _jurisdiction_repo: JurisdictionRepo
    _source_repo: SourceRepo
    _rule_repo: RuleRepo
    _fetcher: SourceFetcher
    _reader: SourceReader
    _llm: ExtractionLLM
    _clock: Callable[[], datetime]

    def __init__(
        self,
        *,
        ingestion_repo: IngestionRepo,
        jurisdiction_repo: JurisdictionRepo,
        source_repo: SourceRepo,
        rule_repo: RuleRepo,
        fetcher: SourceFetcher,
        reader: SourceReader,
        llm: ExtractionLLM,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._ingestion_repo = ingestion_repo
        self._jurisdiction_repo = jurisdiction_repo
        self._source_repo = source_repo
        self._rule_repo = rule_repo
        self._fetcher = fetcher
        self._reader = reader
        self._llm = llm
        self._clock = clock

    def execute(self, url: str) -> IngestionBatch:
        registered = self._ingestion_repo.find_registered_source_by_url(url)
        if registered is None:
            raise EntityNotFoundError("RegisteredSource", url)
        place = self._jurisdiction_repo.find_by_id(registered.jurisdiction_id)
        if place is None:
            raise EntityNotFoundError(
                "Jurisdiction", str(registered.jurisdiction_id)
            )

        started = time.monotonic()
        reading = self._reader.read(self._fetcher.fetch(registered.url))
        if not reading.text.strip():
            raise UnreadableSourceError(
                f"cannot read {url!r}: the page has no text (a script-only"
                + " shell, a consent wall or an empty body)"
            )
        read_at = self._clock()
        self._record_read(registered, place, reading, read_at)

        batch = IngestionBatch.start_from_source(
            id=self._ingestion_repo.next_batch_id(),
            registered_source_id=registered.id,
            model_id=self._llm.model_id,
            prompt_version=self._llm.prompt_version,
            started_at=read_at,
        )
        request = ExtractionRequest(
            place=place_display_name(place.name, registered.region),
            layer=registered.layer,
            source_text=reading.text,
        )
        try:
            extraction = self._llm.extract(request)
        except ExtractionError as exc:
            self._ingestion_repo.save_batch(batch.fail(self._clock()))
            logger.error(
                "ingest_source: run failed batch=%s url=%s reason=%s",
                batch.id,
                url,
                exc,
            )
            raise IngestionRunFailedError(batch.id, str(exc)) from exc

        for pending in self._ingestion_repo.find_pending_batches(registered.id):
            self._ingestion_repo.save_batch(pending.retire())
            logger.info(
                "ingest_source: retired batch=%s url=%s", pending.id, url
            )
        finished = batch.finish(extraction, self._clock())
        self._ingestion_repo.save_batch(finished)
        logger.info(
            "ingest_source: batch=%s url=%s model=%s rules=%d aliases=%d"
            + " parents=%d catch_alls=%d duration_s=%.1f",
            finished.id,
            url,
            finished.model_id,
            len(finished.rules),
            len(finished.aliases),
            len(finished.parents),
            len(finished.catch_alls),
            time.monotonic() - started,
        )
        return finished

    def _record_read(
        self,
        registered: RegisteredSource,
        place: Jurisdiction,
        reading: SourceReading,
        read_at: datetime,
    ) -> None:
        """Upsert the source document by address with what was just read."""
        text_hash = hashlib.sha256(reading.text.encode()).hexdigest()
        stored = self._source_repo.find_by_url(registered.url)
        if stored is not None:
            if stored.jurisdiction_id != registered.jurisdiction_id:
                owner = self._jurisdiction_repo.find_by_id(
                    stored.jurisdiction_id
                )
                raise SourceDocumentPlaceConflictError(
                    registered.url,
                    owner.name if owner is not None else "another place",
                    place.name,
                )
            self._refuse_dropping_cited_text(stored, reading.text)
            document = dataclasses.replace(
                stored,
                fetched_at=read_at,
                source_text=reading.text,
                source_text_hash=text_hash,
            )
        else:
            document = SourceDocument(
                id=self._source_repo.next_identity(),
                jurisdiction_id=registered.jurisdiction_id,
                url=registered.url,
                title=reading.title or registered.url,
                authority_level=REGISTERED_SOURCE_AUTHORITY,
                fetched_at=read_at,
                source_text=reading.text,
                source_text_hash=text_hash,
            )
        self._source_repo.save(document)

    def _refuse_dropping_cited_text(
        self, stored: SourceDocument, new_text: str
    ) -> None:
        """Raise if the new text loses a quote an approved rule cites."""
        if new_text == stored.source_text:
            return
        normalized = normalize(new_text)
        dropped = [
            rule.source_quote
            for rule in self._rule_repo.find_for_jurisdiction(
                stored.jurisdiction_id
            )
            if rule.source_document_id == stored.id
            and normalize(rule.source_quote) not in normalized
        ]
        if dropped:
            logger.warning(
                "ingest_source: kept cited text url=%s dropped_quotes=%d",
                stored.url,
                len(dropped),
            )
            raise CitedSourceTextChangeError(stored.url, dropped)
