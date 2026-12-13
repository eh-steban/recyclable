"""PgIngestionRepo round trips: registered sources and batches."""

import uuid
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from src.domain.exceptions import DuplicateAggregateError
from src.domain.ingestion.extraction_llm import (
    ExtractedAlias,
    ExtractedParent,
    ExtractedRule,
    Extraction,
)
from src.domain.ingestion.proposals import (
    BatchState,
    IngestionBatch,
    RunState,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    SourceLayer,
)
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from tests.utils.builders.knowledge_base import make_jurisdiction

_STARTED = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_FINISHED = datetime(2026, 12, 13, 9, 4, tzinfo=UTC)


def _denver(session: Session) -> JurisdictionId:
    jurisdiction = make_jurisdiction(slug=f"denver-{uuid.uuid4()}")
    PgJurisdictionRepo(session).save(jurisdiction)
    session.flush()
    return jurisdiction.id


def _register(
    repo: PgIngestionRepo,
    jurisdiction_id: JurisdictionId,
    *,
    url: str | None = None,
    pages: str | None = None,
) -> RegisteredSource:
    source = RegisteredSource(
        id=repo.next_registered_source_id(),
        url=url or f"https://example.gov/{uuid.uuid4()}",
        jurisdiction_id=jurisdiction_id,
        layer=SourceLayer.LOCAL,
        region="Colorado",
        pages=pages,
    )
    repo.save_registered_source(source)
    return source


def _extraction() -> Extraction:
    return Extraction(
        rules=(
            ExtractedRule(
                material="steel can",
                source_wording="Tin and steel cans, like soup, fruit,"
                + " vegetable, and pet food cans",
                stated_support="Denver takes tin and steel cans.",
                accepted_status=AcceptedStatus.ACCEPTED,
                disposition=Disposition.CURBSIDE_RECYCLE,
                steps=(
                    "All items should be empty and free of food residue.",
                    "2 inches or larger.",
                ),
            ),
            ExtractedRule(
                material="plastic bucket",
                qualifier="over 5 gallons",
                source_wording="Plastic buckets over 5 gallons",
                stated_support="Large buckets are not accepted.",
                accepted_status=AcceptedStatus.REJECTED,
                disposition=Disposition.LANDFILL,
                effective_from=date(2027, 1, 1),
            ),
        ),
        aliases=(
            ExtractedAlias(
                material="steel can",
                alias="tin can",
                reason="Tin cans are tin-plated steel.",
            ),
            ExtractedAlias(
                material="metal can",
                alias="soup can",
                reason="Soup cans are steel or aluminum.",
            ),
        ),
        parents=(
            ExtractedParent(
                name="metal can", children=("aluminum can", "steel can")
            ),
        ),
        catch_all="Unlisted items do not go in the recycling.",
    )


@pytest.mark.integration
def test_a_registered_source_round_trips_by_address(
    db_session: Session,
) -> None:
    repo = PgIngestionRepo(db_session)
    source = _register(repo, _denver(db_session), pages="102-106")
    db_session.flush()

    assert repo.find_registered_source_by_url(source.url) == source
    assert repo.find_registered_source_by_url("https://nope.gov/") is None


@pytest.mark.integration
def test_registering_again_updates_the_one_row(db_session: Session) -> None:
    repo = PgIngestionRepo(db_session)
    first = _register(repo, _denver(db_session))
    db_session.flush()
    updated = RegisteredSource(
        id=first.id,
        url=first.url,
        jurisdiction_id=first.jurisdiction_id,
        layer=SourceLayer.STATE,
        region="United States",
    )

    repo.save_registered_source(updated)
    db_session.flush()

    assert repo.find_registered_source_by_url(first.url) == updated
    count = db_session.execute(
        text("SELECT count(*) FROM registered_sources WHERE url = :url"),
        {"url": first.url},
    ).scalar_one()
    assert count == 1


@pytest.mark.integration
def test_a_second_registration_at_the_same_address_is_refused(
    db_session: Session,
) -> None:
    repo = PgIngestionRepo(db_session)
    jurisdiction_id = _denver(db_session)
    first = _register(repo, jurisdiction_id)
    db_session.flush()

    with pytest.raises(DuplicateAggregateError):
        _ = _register(repo, jurisdiction_id, url=first.url)


@pytest.mark.integration
def test_a_finished_batch_round_trips_with_its_proposals(
    db_session: Session,
) -> None:
    repo = PgIngestionRepo(db_session)
    source = _register(repo, _denver(db_session))
    batch = IngestionBatch.start_from_source(
        id=repo.next_batch_id(),
        registered_source_id=source.id,
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v1",
        started_at=_STARTED,
    ).finish(_extraction(), _FINISHED)

    repo.save_batch(batch)
    db_session.flush()
    db_session.expire_all()

    assert repo.find_batch(batch.id) == batch


@pytest.mark.integration
def test_pending_batches_are_found_per_source_and_retire(
    db_session: Session,
) -> None:
    repo = PgIngestionRepo(db_session)
    jurisdiction_id = _denver(db_session)
    source = _register(repo, jurisdiction_id)
    other = _register(repo, jurisdiction_id)
    batches = [
        IngestionBatch.start_from_source(
            id=repo.next_batch_id(),
            registered_source_id=registered.id,
            model_id="claude-opus-5-5",
            prompt_version="extract_rules_v1",
            started_at=_STARTED,
        ).finish(_extraction(), _FINISHED)
        for registered in (source, other)
    ]
    for batch in batches:
        repo.save_batch(batch)
    db_session.flush()

    [pending] = repo.find_pending_batches(source.id)
    assert pending.id == batches[0].id

    repo.save_batch(pending.retire())
    db_session.flush()
    db_session.expire_all()

    assert repo.find_pending_batches(source.id) == []
    stored = repo.find_batch(pending.id)
    assert stored is not None
    assert stored.state is BatchState.RETIRED
    assert len(stored.rules) == 2


@pytest.mark.integration
def test_a_failed_run_round_trips(db_session: Session) -> None:
    repo = PgIngestionRepo(db_session)
    source = _register(repo, _denver(db_session))
    batch = IngestionBatch.start_from_source(
        id=repo.next_batch_id(),
        registered_source_id=source.id,
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v1",
        started_at=_STARTED,
    ).fail(_FINISHED)

    repo.save_batch(batch)
    db_session.flush()

    stored = repo.find_batch(batch.id)
    assert stored is not None
    assert stored.run_state is RunState.FAILED
    assert stored.rules == ()
