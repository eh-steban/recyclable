"""Two changes to one batch at once: the second waits, then builds on the
first instead of writing over it."""

import time
import uuid
from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from src.api.deps import get_review_batch
from src.application.review_batch import ReviewBatch
from src.domain.ingestion.proposals import (
    BatchProposals,
    BatchState,
    IngestionBatch,
    RuleProposal,
    RuleProposalState,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    SourceLayer,
)
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.material_repo import PgMaterialRepo
from src.infra.db.repos.rule_repo import PgRuleRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from tests.utils.builders.knowledge_base import make_jurisdiction

_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_WAITING = text(
    "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
    + " AND datname = current_database()"
)


def _rule(material: str) -> RuleProposal:
    return RuleProposal(
        material=material,
        source_wording=material,
        stated_support=material,
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        quote=material,
    )


@pytest.fixture()
def batch(db_engine: Engine) -> Generator[IngestionBatch]:
    """A committed pending batch of two rules, deleted afterwards."""
    place = make_jurisdiction(slug=f"denver-{uuid.uuid4()}")
    with Session(db_engine) as session:
        PgJurisdictionRepo(session).save(place)
        session.flush()
        repo = PgIngestionRepo(session)
        source = RegisteredSource(
            id=repo.next_registered_source_id(),
            url=f"https://example.gov/{uuid.uuid4()}",
            jurisdiction_id=place.id,
            layer=SourceLayer.LOCAL,
            region="Colorado",
        )
        repo.save_registered_source(source)
        stored = IngestionBatch.start_from_source(
            id=repo.next_batch_id(),
            registered_source_id=source.id,
            model_id="claude-opus-5-5",
            prompt_version="extract_rules_v1",
            started_at=_AT,
        ).finish(BatchProposals(rules=(_rule("jar"), _rule("tub"))), _AT)
        repo.save_batch(stored)
        session.commit()
    yield stored
    with Session(db_engine) as session:
        for statement, value in (
            ("DELETE FROM ingestion_batches WHERE id = :v", stored.id),
            ("DELETE FROM registered_sources WHERE id = :v", source.id),
            ("DELETE FROM jurisdictions WHERE id = :v", place.id),
        ):
            _ = session.execute(text(statement), {"v": value.value})
        session.commit()


def _review(session: Session) -> ReviewBatch:
    return get_review_batch(
        session=session,
        material_repo=PgMaterialRepo(session),
        rule_repo=PgRuleRepo(session),
        source_repo=PgSourceDocumentRepo(session),
    )


def _run_together(
    engine: Engine,
    first: Callable[[Session], object],
    second: Callable[[Session], object],
) -> None:
    """Start `second` while `first` is done but not committed, and commit
    `first` only once `second` is waiting on it."""

    def run_second() -> None:
        with Session(engine) as session:
            _ = second(session)
            session.commit()

    with ThreadPoolExecutor(1) as pool, Session(engine) as session:
        _ = first(session)
        other = pool.submit(run_second)
        deadline = time.monotonic() + 5
        with engine.connect() as watcher:
            while not watcher.execute(_WAITING).scalar_one():
                assert time.monotonic() < deadline, "the second never waited"
                watcher.rollback()
                time.sleep(0.02)
        session.commit()
        other.result(timeout=5)


@pytest.mark.integration
def test_two_rejections_at_once_both_hold(
    db_engine: Engine, batch: IngestionBatch
) -> None:
    jar, tub = (r.id for r in batch.rules)

    _run_together(
        db_engine,
        lambda s: _review(s).reject_rule(batch.id, jar),
        lambda s: _review(s).reject_rule(batch.id, tub),
    )

    with Session(db_engine) as session:
        stored = PgIngestionRepo(session).find_batch(batch.id)
    assert stored is not None
    assert [r.state for r in stored.rules] == [RuleProposalState.REJECTED] * 2


@pytest.mark.integration
def test_a_new_run_does_not_retire_a_batch_approved_meanwhile(
    db_engine: Engine, batch: IngestionBatch
) -> None:
    source_id = batch.registered_source_id
    assert source_id is not None

    def approve(session: Session) -> None:
        repo = PgIngestionRepo(session)
        held = repo.find_batch_to_change(batch.id)
        assert held is not None
        repo.save_batch(held.approve())

    def retire(session: Session) -> None:
        repo = PgIngestionRepo(session)
        for pending in repo.find_pending_batches(source_id):
            repo.save_batch(pending.retire())

    _run_together(db_engine, approve, retire)

    with Session(db_engine) as session:
        stored = PgIngestionRepo(session).find_batch(batch.id)
    assert stored is not None
    assert stored.state is BatchState.APPROVED
