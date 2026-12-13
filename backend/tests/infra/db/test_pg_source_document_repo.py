"""PgSourceDocumentRepo: addresses are immutable and unique (INV-DATA-003)."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from src.domain.exceptions import (
    DuplicateAggregateError,
    SourceUrlImmutableError,
)
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.source import SourceDocument
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_source_document,
)

_READ_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)


def _jurisdiction(session: Session) -> JurisdictionId:
    jurisdiction = make_jurisdiction(slug=f"denver-{uuid.uuid4()}")
    PgJurisdictionRepo(session).save(jurisdiction)
    session.flush()
    return jurisdiction.id


def _stored_url(session: Session, document: SourceDocument) -> str | None:
    return session.execute(
        text("SELECT url FROM source_documents WHERE id = :id"),
        {"id": document.id.value},
    ).scalar_one_or_none()


@pytest.mark.integration
def test_a_changed_address_on_an_existing_source_is_refused(
    db_session: Session,
) -> None:
    repo = PgSourceDocumentRepo(db_session)
    original = make_source_document(
        jurisdiction_id=_jurisdiction(db_session),
        url=f"https://example.gov/{uuid.uuid4()}",
    )
    repo.save(original)
    db_session.flush()
    moved = make_source_document(
        id=original.id,
        jurisdiction_id=original.jurisdiction_id,
        url="https://example.gov/moved",
        source_text="Different text, so the content guard would update.",
    )

    with pytest.raises(SourceUrlImmutableError, match="moved"):
        repo.save(moved)

    assert _stored_url(db_session, original) == original.url


@pytest.mark.integration
def test_a_second_source_at_the_same_address_is_refused(
    db_session: Session,
) -> None:
    repo = PgSourceDocumentRepo(db_session)
    jurisdiction_id = _jurisdiction(db_session)
    url = f"https://example.gov/{uuid.uuid4()}"
    repo.save(make_source_document(jurisdiction_id=jurisdiction_id, url=url))
    db_session.flush()

    with pytest.raises(DuplicateAggregateError):
        repo.save(
            make_source_document(jurisdiction_id=jurisdiction_id, url=url)
        )
        db_session.flush()


@pytest.mark.integration
def test_a_source_is_found_by_its_address(db_session: Session) -> None:
    repo = PgSourceDocumentRepo(db_session)
    document = make_source_document(
        jurisdiction_id=_jurisdiction(db_session),
        url=f"https://example.gov/{uuid.uuid4()}",
        fetched_at=_READ_AT,
    )
    repo.save(document)
    db_session.flush()

    assert repo.find_by_url(document.url) == document
    assert repo.find_by_url("https://example.gov/nothing-here") is None


@pytest.mark.integration
def test_reading_unchanged_text_again_records_the_new_read_time(
    db_session: Session,
) -> None:
    repo = PgSourceDocumentRepo(db_session)
    document = make_source_document(
        jurisdiction_id=_jurisdiction(db_session),
        url=f"https://example.gov/{uuid.uuid4()}",
        fetched_at=_READ_AT,
    )
    repo.save(document)
    db_session.flush()
    later = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)

    repo.save(
        make_source_document(
            id=document.id,
            jurisdiction_id=document.jurisdiction_id,
            url=document.url,
            fetched_at=later,
            source_text=document.source_text,
        )
    )
    db_session.flush()
    db_session.expire_all()

    found = repo.find_by_url(document.url)
    assert found is not None
    assert found.fetched_at == later
