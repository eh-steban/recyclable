"""IngestSource: one run on a registered source, ending in a pending batch.

The run reads the source, records what it read on the source document,
asks the model, verifies its proposals (anchoring and Jev), and saves the
batch. A second run on the source is refused, and a run that dies is
failed (D46, D41). While Jev is unreachable the run is saved, and
committed, as waiting (TR-08); a day of waiting, or a Jev error that will
not clear, fails the run (D41). Only a
run that extracted retires the source's pending batch (TR-04,
INV-OPS-002); a failed run records itself and leaves it pending. A
refused fetch, an unreadable or empty reading, or a document under
another place raises before anything is written (TR-02). A new text
replaces the stored one, which is kept as a version, so what an approved
rule quotes stays readable (TR-25). The model is shown the stored
materials and links each rule to one (D36); a rule that meets a current
rule replaces it, or is left out when nothing changed (AC-65, AC-66,
TR-11). Proposals are all it writes; `rules` is never touched
(INV-LLM-003), so the request path stays on the approved rules whatever
the run does (INV-OPS-001).
"""

import dataclasses
import hashlib
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Final

from src.domain.exceptions import (
    DomainError,
    EntityNotFoundError,
    SourceDocumentPlaceConflictError,
)
from src.domain.ingestion.extraction_llm import (
    ExtractionError,
    ExtractionLLM,
    ExtractionRequest,
    StoredMaterial,
    place_display_name,
)
from src.domain.ingestion.ingestion_repo import IngestionRepo
from src.domain.ingestion.jev import JevJudge, JevUnavailable
from src.domain.ingestion.proposals import (
    BatchOrigin,
    BatchProposals,
    IngestionBatch,
    IngestionBatchId,
    RuleProposalState,
)
from src.domain.ingestion.registered_source import RegisteredSource
from src.domain.ingestion.reingestion import (
    against_current_rules,
    keeping_borrowed_steps,
)
from src.domain.ingestion.run_lock import SourceRunLock
from src.domain.ingestion.source_fetcher import (
    SourceFetcher,
    SourceReader,
    SourceReading,
    UnreadableSourceError,
)
from src.domain.ingestion.verification import (
    JevOutageError,
    VerificationLoop,
)
from src.domain.knowledge_base.jurisdiction import Jurisdiction
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo
from src.domain.knowledge_base.material import Material
from src.domain.knowledge_base.material_repo import MaterialRepo
from src.domain.knowledge_base.rule_repo import RuleRepo
from src.domain.knowledge_base.source import SourceDocument, SourceTextVersion
from src.domain.knowledge_base.source_repo import SourceRepo

logger = logging.getLogger(__name__)

# Hand-registered sources are official pages (D4): 1 = official municipal.
REGISTERED_SOURCE_AUTHORITY: Final = 1


class IngestionRunFailedError(DomainError):
    """The run's extraction or verification failed; it is saved failed."""

    batch_id: IngestionBatchId

    def __init__(self, batch_id: IngestionBatchId, reason: str) -> None:
        self.batch_id = batch_id
        super().__init__(f"ingestion run {batch_id} failed: {reason}")


def _now() -> datetime:
    return datetime.now(tz=UTC)


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class IngestSource:
    _ingestion_repo: IngestionRepo
    _jurisdiction_repo: JurisdictionRepo
    _source_repo: SourceRepo
    _rule_repo: RuleRepo
    _material_repo: MaterialRepo
    _fetcher: SourceFetcher
    _reader: SourceReader
    _llm: ExtractionLLM
    _judge: JevJudge
    _run_lock: SourceRunLock
    _sleep: Callable[[float], None]
    _commit_progress: Callable[[], None]
    _clock: Callable[[], datetime]

    def __init__(
        self,
        *,
        ingestion_repo: IngestionRepo,
        jurisdiction_repo: JurisdictionRepo,
        source_repo: SourceRepo,
        rule_repo: RuleRepo,
        material_repo: MaterialRepo,
        fetcher: SourceFetcher,
        reader: SourceReader,
        llm: ExtractionLLM,
        judge: JevJudge,
        run_lock: SourceRunLock,
        commit_progress: Callable[[], None],
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        """`commit_progress` makes what the run saved so far durable, so
        a waiting run shows as waiting while it sleeps, and the run's end
        is committed while it still holds its source."""
        self._ingestion_repo = ingestion_repo
        self._jurisdiction_repo = jurisdiction_repo
        self._source_repo = source_repo
        self._rule_repo = rule_repo
        self._material_repo = material_repo
        self._fetcher = fetcher
        self._reader = reader
        self._llm = llm
        self._judge = judge
        self._run_lock = run_lock
        self._commit_progress = commit_progress
        self._sleep = sleep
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

        with self._run_lock.hold(registered.id):
            return self._run(registered, place, url)

    def _run(
        self, registered: RegisteredSource, place: Jurisdiction, url: str
    ) -> IngestionBatch:
        started = time.monotonic()
        reading = self._reader.read(
            self._fetcher.fetch(registered.url),
            registered.pages,
            in_columns=registered.in_columns,
        )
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
        stored = self._material_repo.all_materials()
        request = ExtractionRequest(
            place=place_display_name(place.name, registered.region),
            layer=registered.layer,
            source_text=reading.text,
            materials=tuple(
                StoredMaterial(slug=m.slug, name=m.canonical_name)
                for m in stored
            ),
        )
        current = batch
        committed = False

        def save(changed: IngestionBatch) -> None:
            nonlocal current, committed
            current = changed
            self._ingestion_repo.save_batch(current)
            self._commit_progress()
            committed = True

        loop = VerificationLoop(
            judge=self._judge, sleep=self._sleep, clock=self._clock
        )
        try:
            try:
                proposals = loop.run(
                    self._llm.extract(request),
                    reading.text,
                    source_title=reading.title,
                    reextract=lambda: self._llm.extract(request),
                    on_wait=lambda: save(current.wait()),
                    on_resume=lambda: save(current.resume()),
                )
            except (ExtractionError, JevOutageError, JevUnavailable) as exc:
                self._ingestion_repo.save_batch(current.fail(self._clock()))
                self._commit_progress()
                logger.error(
                    "ingest_source: run failed batch=%s url=%s reason=%s",
                    batch.id,
                    url,
                    exc,
                )
                raise IngestionRunFailedError(batch.id, str(exc)) from exc
            if registered.drop_off:
                proposals = proposals.at_drop_off()
            proposals = self._against_current(registered, proposals, stored)
            finished = self._finish(registered, current, proposals, url)
        except IngestionRunFailedError:
            raise
        except BaseException as exc:
            if committed:
                self._fail_committed(current, url, exc)
            raise
        logger.info(
            "ingest_source: batch=%s url=%s model=%s rules=%d aliases=%d"
            + " parents=%d catch_alls=%d dropped=%d failed=%d"
            + " duration_s=%.1f",
            finished.id,
            url,
            finished.model_id,
            len(finished.rules),
            len(finished.aliases),
            len(finished.parents),
            len(finished.catch_alls),
            len(finished.dropped),
            sum(r.state is RuleProposalState.FAILED for r in finished.rules),
            time.monotonic() - started,
        )
        return finished

    def _against_current(
        self,
        registered: RegisteredSource,
        proposals: BatchProposals,
        stored: list[Material],
    ) -> BatchProposals:
        place = registered.jurisdiction_id
        current = self._rule_repo.find_for_jurisdiction(place)
        pages = self._source_repo.find_for_jurisdiction(place)
        met = keeping_borrowed_steps(
            against_current_rules(
                proposals,
                current,
                stored,
                drop_off=registered.drop_off,
                pages=pages,
                url=registered.url,
            ),
            current,
            [
                rule
                for batch in self._ingestion_repo.find_pending_batches(
                    registered.id
                )
                if batch.origin is BatchOrigin.SOURCE
                for rule in batch.rules
            ],
            pages,
            registered.url,
        )
        logger.info(
            "ingest_source: url=%s unchanged_rules_left_out=%d"
            + " replacements=%d",
            registered.url,
            len(proposals.rules) - len(met.rules),
            sum(r.replaces_rule_id is not None for r in met.rules),
        )
        return met

    def _finish(
        self,
        registered: RegisteredSource,
        current: IngestionBatch,
        proposals: BatchProposals,
        url: str,
    ) -> IngestionBatch:
        for pending in self._ingestion_repo.find_pending_batches(registered.id):
            # An owner's correction is not a run's to retire (D22).
            ours = pending.origin is BatchOrigin.SOURCE
            if pending.id == current.id or not ours:
                continue
            self._ingestion_repo.save_batch(pending.retire())
            logger.info(
                "ingest_source: retired batch=%s url=%s", pending.id, url
            )
        finished = current.finish(proposals, self._clock())
        self._ingestion_repo.save_batch(finished)
        self._commit_progress()
        return finished

    def _fail_committed(
        self, current: IngestionBatch, url: str, exc: BaseException
    ) -> None:
        """Commit the failure of a run already committed as waiting or
        running, so a crash never leaves it so (D41, AC-45).

        If the failure cannot be committed either, FailStalledRuns fails
        the run once its process is gone.
        """
        logger.error(
            "ingest_source: run interrupted batch=%s url=%s reason=%r",
            current.id,
            url,
            exc,
        )
        try:
            self._ingestion_repo.save_batch(current.fail(self._clock()))
            self._commit_progress()
        except Exception:
            logger.exception(
                "ingest_source: could not record the failure batch=%s",
                current.id,
            )

    def _record_read(
        self,
        registered: RegisteredSource,
        place: Jurisdiction,
        reading: SourceReading,
        read_at: datetime,
    ) -> None:
        """Upsert the source document by address with what was just read."""
        text_hash = _text_hash(reading.text)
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
            if stored.source_text != reading.text:
                self._source_repo.save_text_version(
                    SourceTextVersion(
                        source_document_id=stored.id,
                        source_text=stored.source_text,
                        source_text_hash=_text_hash(stored.source_text),
                        fetched_at=stored.fetched_at,
                    )
                )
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
