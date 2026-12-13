"""`python -m src.cli ingest --source <url>` against a real database.

The fetcher and the model are fakes; the database, the repos and the
transaction are real, so these tests pin what a run commits.
"""

from typing import cast

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

import src.cli.ingest as ingest_cli
from src.application.register_source import RegisterSourceCommand
from src.cli.seed import run_seed
from src.cli.sources import run_register
from src.config import settings
from src.domain.ingestion.extraction_llm import ExtractionError
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.ingestion.source_fetcher import (
    FetchError,
    UnreadableSourceError,
)
from tests.utils.fakes.extraction_llm import (
    DENVER_PAGE,
    FakeExtractionLLM,
    denver_page_extraction,
)
from tests.utils.fakes.source_fetcher import (
    FakeSourceFetcher,
    PlainTextReader,
    RefusingReader,
)

_PAGE_TEXT = "Metals. Accepted: Aluminum beverage cans."
# The seeded denver-easy page its approved rules quote.
_SEEDED_PAGE = (
    "https://denvergov.org/Government/Agencies-Departments-Offices/"
    + "Agencies-Departments-Offices-Directory/Recycle-Compost-Trash/Recycle/"
    + "Accepted-for-Recycling"
)


def _count(engine: Engine, table: str) -> int:
    with Session(engine) as session:
        return cast(
            int,
            session.execute(text(f"SELECT count(*) FROM {table}")).scalar(),
        )


@pytest.fixture()
def registered_db(db_engine: Engine, clean_db: None) -> Engine:
    _ = clean_db
    with Session(db_engine) as session, session.begin():
        run_seed("denver-easy", session)
        _ = run_register(
            RegisterSourceCommand(
                url=DENVER_PAGE,
                place_slug="denver-co-us",
                layer=SourceLayer.LOCAL,
                region="Colorado",
            ),
            session,
        )
    return db_engine


def _ingest(engine: Engine, llm: FakeExtractionLLM) -> str:
    return ingest_cli.ingest_and_report(
        DENVER_PAGE,
        engine,
        fetcher=FakeSourceFetcher(_PAGE_TEXT.encode()),
        reader=PlainTextReader(title="Accepted for Recycling"),
        llm=llm,
    )


@pytest.mark.integration
def test_ingest_commits_a_pending_batch_and_prints_it(
    registered_db: Engine,
) -> None:
    extraction = denver_page_extraction()

    printed = _ingest(registered_db, FakeExtractionLLM(extraction))

    assert _count(registered_db, "ingestion_batches") == 1
    assert _count(registered_db, "rule_proposals") == len(extraction.rules)
    assert _count(registered_db, "alias_proposals") == len(extraction.aliases)
    assert _count(registered_db, "parent_material_proposals") == 1
    assert _count(registered_db, "catch_all_proposals") == 1
    assert "steel can" in printed
    assert (
        "Tin and steel cans, like soup, fruit, vegetable, and pet food cans"
        in printed
    )
    assert DENVER_PAGE in printed
    assert "tin can -> steel can" in printed
    assert "metal can: aluminum can, steel can" in printed
    assert "If an item is not listed, do not put it in the recycling." in (
        printed
    )


@pytest.mark.integration
def test_ingest_twice_keeps_one_source_and_one_pending_batch(
    registered_db: Engine,
) -> None:
    llm = FakeExtractionLLM(denver_page_extraction())

    _ = _ingest(registered_db, llm)
    _ = _ingest(registered_db, llm)

    with Session(registered_db) as session:
        states = session.execute(
            text("SELECT state FROM ingestion_batches ORDER BY started_at")
        ).scalars()
        assert list(states) == ["retired", "pending"]
        documents = session.execute(
            text("SELECT count(*) FROM source_documents WHERE url = :url"),
            {"url": DENVER_PAGE},
        ).scalar_one()
    assert documents == 1
    assert _count(registered_db, "registered_sources") == 1


@pytest.mark.integration
def test_a_failed_run_is_committed_as_failed_with_no_proposals(
    registered_db: Engine,
) -> None:
    failing = FakeExtractionLLM(error=ExtractionError("reply was not JSON"))

    with pytest.raises(SystemExit) as exit_info:
        _ = _ingest(registered_db, failing)

    assert exit_info.value.code == 1
    with Session(registered_db) as session:
        run_states = session.execute(
            text("SELECT run_state FROM ingestion_batches")
        ).scalars()
        assert list(run_states) == ["failed"]
    assert _count(registered_db, "rule_proposals") == 0


@pytest.mark.integration
def test_a_failed_run_leaves_the_pending_batch_pending(
    registered_db: Engine,
) -> None:
    _ = _ingest(registered_db, FakeExtractionLLM(denver_page_extraction()))
    failing = FakeExtractionLLM(error=ExtractionError("reply was not JSON"))

    with pytest.raises(SystemExit):
        _ = _ingest(registered_db, failing)

    with Session(registered_db) as session:
        states = session.execute(
            text(
                "SELECT state, run_state FROM ingestion_batches"
                + " ORDER BY started_at"
            )
        ).all()
    assert [tuple(row) for row in states] == [
        ("pending", "finished"),
        ("pending", "failed"),
    ]


@pytest.mark.integration
def test_an_unreadable_source_commits_nothing(
    registered_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    sources_before = _count(registered_db, "source_documents")
    llm = FakeExtractionLLM(denver_page_extraction())

    with pytest.raises(SystemExit) as exit_info:
        _ = ingest_cli.ingest_and_report(
            DENVER_PAGE,
            registered_db,
            fetcher=FakeSourceFetcher(_PAGE_TEXT.encode()),
            reader=RefusingReader(
                UnreadableSourceError("content type 'application/pdf'")
            ),
            llm=llm,
        )

    assert exit_info.value.code == 1
    assert "could not read" in capsys.readouterr().err
    assert _count(registered_db, "ingestion_batches") == 0
    assert _count(registered_db, "source_documents") == sources_before
    assert llm.requests == []


def _seeded_text(engine: Engine) -> str:
    with Session(engine) as session:
        return cast(
            str,
            session.execute(
                text("SELECT source_text FROM source_documents WHERE url = :u"),
                {"u": _SEEDED_PAGE},
            ).scalar_one(),
        )


@pytest.mark.integration
def test_reading_text_that_drops_an_approved_quote_commits_nothing(
    registered_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with Session(registered_db) as session, session.begin():
        _ = run_register(
            RegisterSourceCommand(
                url=_SEEDED_PAGE,
                place_slug="denver-co-us",
                layer=SourceLayer.LOCAL,
                region="Colorado",
            ),
            session,
        )
    before = _seeded_text(registered_db)
    llm = FakeExtractionLLM(denver_page_extraction())

    with pytest.raises(SystemExit) as exit_info:
        _ = ingest_cli.ingest_and_report(
            _SEEDED_PAGE,
            registered_db,
            fetcher=FakeSourceFetcher(_PAGE_TEXT.encode()),
            reader=PlainTextReader(),
            llm=llm,
        )

    assert exit_info.value.code == 1
    assert "approved rule" in capsys.readouterr().err
    assert _seeded_text(registered_db) == before
    assert _count(registered_db, "ingestion_batches") == 0
    assert llm.requests == []


@pytest.mark.integration
def test_a_refused_fetch_commits_nothing(
    registered_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    sources_before = _count(registered_db, "source_documents")

    with pytest.raises(SystemExit) as exit_info:
        _ = ingest_cli.ingest_and_report(
            DENVER_PAGE,
            registered_db,
            fetcher=FakeSourceFetcher(
                refusal=FetchError("resolved to private address '10.0.0.1'")
            ),
            reader=PlainTextReader(),
            llm=FakeExtractionLLM(denver_page_extraction()),
        )

    assert exit_info.value.code == 1
    assert "private" in capsys.readouterr().err
    assert _count(registered_db, "ingestion_batches") == 0
    assert _count(registered_db, "source_documents") == sources_before


@pytest.mark.integration
def test_an_unregistered_address_exits_nonzero(
    registered_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    fetcher = FakeSourceFetcher(_PAGE_TEXT.encode())

    with pytest.raises(SystemExit) as exit_info:
        _ = ingest_cli.ingest_and_report(
            "https://example.com/not-registered",
            registered_db,
            fetcher=fetcher,
            reader=PlainTextReader(),
            llm=FakeExtractionLLM(denver_page_extraction()),
        )

    assert exit_info.value.code == 1
    assert "sources register" in capsys.readouterr().err
    assert fetcher.fetched == []


def test_ingest_without_an_api_key_exits_nonzero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(settings, "anthropic_api_key", "")

    with pytest.raises(SystemExit) as exit_info:
        ingest_cli.main(["--source", DENVER_PAGE])

    assert exit_info.value.code == 1
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err
