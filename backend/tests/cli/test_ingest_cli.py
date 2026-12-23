"""`python -m src.cli ingest --source <url>` against a real database.

The fetcher, the model and Jev are fakes; the database, the repos and
the transaction are real, so these tests pin what a run commits. The
page is the eval set's snapshot of Denver's accepted-items page.
"""

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import cast

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

import src.cli.ingest as ingest_cli
from src.application.register_source import RegisterSourceCommand
from src.cli.seed import run_seed
from src.cli.sources import run_register
from src.config import settings
from src.domain.ingestion.extraction_llm import (
    ExtractedRule,
    Extraction,
    ExtractionError,
)
from src.domain.ingestion.jev import JevAnswer
from src.domain.ingestion.proposals import (
    BatchProposals,
    CatchAllProposal,
    IngestionBatch,
    IngestionBatchId,
)
from src.domain.ingestion.registered_source import (
    RegisteredSourceId,
    SourceLayer,
)
from src.domain.ingestion.source_fetcher import (
    FetchError,
    UnreadableSourceError,
)
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition
from src.infra.db.source_run_lock import PgSourceRunLock
from tests.regression.extraction_set import load_extraction_set
from tests.utils.fakes.extraction_llm import (
    DENVER_PAGE,
    FakeExtractionLLM,
    denver_page_extraction,
)
from tests.utils.fakes.jev_judge import FakeJevJudge, no, yes
from tests.utils.fakes.source_fetcher import (
    FakeSourceFetcher,
    PlainTextReader,
    RefusingReader,
)


def _page_text() -> str:
    source = load_extraction_set().source(DENVER_PAGE)
    assert source is not None
    return source.text


_PAGE_TEXT = _page_text()
_TIN_LINE = "Tin and steel cans, like soup, fruit, vegetable, and pet food cans"
# The verify-fixture page its approved rules quote.
_SEEDED_PAGE = "https://synthetic.example.com/recycling-guide"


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
        run_seed("verify-fixture", session)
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


def _ingest(
    engine: Engine,
    llm: FakeExtractionLLM,
    judge: FakeJevJudge | None = None,
) -> str:
    return ingest_cli.ingest_and_report(
        DENVER_PAGE,
        engine,
        fetcher=FakeSourceFetcher(_PAGE_TEXT.encode()),
        reader=PlainTextReader(title="Accepted for Recycling"),
        llm=llm,
        judge=judge or FakeJevJudge(),
    )


@pytest.mark.integration
def test_ingest_commits_a_pending_batch_and_prints_it(
    registered_db: Engine,
) -> None:
    extraction = denver_page_extraction()

    printed = _ingest(registered_db, FakeExtractionLLM(extraction))

    assert _count(registered_db, "ingestion_batches") == 1
    assert _count(registered_db, "rule_proposals") == len(extraction.rules)
    # The model's aliases, and the names the page itself gives two items.
    assert _count(registered_db, "alias_proposals") == (
        len(extraction.aliases) + 2
    )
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


def _registered_id(engine: Engine, url: str) -> RegisteredSourceId:
    with Session(engine) as session:
        found = session.execute(
            text("SELECT id FROM registered_sources WHERE url = :url"),
            {"url": url},
        ).scalar_one()
    return RegisteredSourceId(cast(uuid.UUID, found))


def _insert_waiting_run(engine: Engine, source_id: RegisteredSourceId) -> str:
    batch_id = str(uuid.uuid4())
    with Session(engine) as session, session.begin():
        _ = session.execute(
            text(
                "INSERT INTO ingestion_batches (id, origin,"
                + " registered_source_id, model_id, prompt_version, state,"
                + " run_state, started_at) VALUES (:id, 'source', :source,"
                + " 'claude-opus-5-5', 'extract_rules_v1', 'pending',"
                + " 'waiting', now() - interval '2 hours')"
            ),
            {"id": batch_id, "source": source_id.value},
        )
    return batch_id


def _run_state(engine: Engine, batch_id: str) -> tuple[str, bool]:
    with Session(engine) as session:
        row = session.execute(
            text(
                "SELECT run_state, finished_at IS NOT NULL"
                + " FROM ingestion_batches WHERE id = :id"
            ),
            {"id": batch_id},
        ).one()
    return str(row[0]), bool(row[1])


_OTHER_PAGE = "https://www.denvergov.org/Recycle/Other"


@pytest.mark.integration
def test_ingest_fails_a_waiting_run_no_process_holds(
    registered_db: Engine,
) -> None:
    stalled = _insert_waiting_run(
        registered_db, _registered_id(registered_db, DENVER_PAGE)
    )

    _ = _ingest(registered_db, FakeExtractionLLM(denver_page_extraction()))

    assert _run_state(registered_db, stalled) == ("failed", True)


@pytest.mark.integration
def test_ingest_leaves_a_run_another_process_holds(
    registered_db: Engine,
) -> None:
    with Session(registered_db) as session, session.begin():
        _ = run_register(
            RegisterSourceCommand(
                url=_OTHER_PAGE,
                place_slug="denver-co-us",
                layer=SourceLayer.LOCAL,
                region="Colorado",
            ),
            session,
        )
    other = _registered_id(registered_db, _OTHER_PAGE)
    live = _insert_waiting_run(registered_db, other)

    with PgSourceRunLock(registered_db).hold(other):
        _ = _ingest(registered_db, FakeExtractionLLM(denver_page_extraction()))

    assert _run_state(registered_db, live) == ("waiting", False)


@pytest.mark.integration
def test_a_second_run_on_a_source_exits_nonzero_and_writes_nothing(
    registered_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    denver = _registered_id(registered_db, DENVER_PAGE)
    fetcher = FakeSourceFetcher(_PAGE_TEXT.encode())

    with (
        PgSourceRunLock(registered_db).hold(denver),
        pytest.raises(SystemExit) as exit_info,
    ):
        _ = ingest_cli.ingest_and_report(
            DENVER_PAGE,
            registered_db,
            fetcher=fetcher,
            reader=PlainTextReader(),
            llm=FakeExtractionLLM(denver_page_extraction()),
            judge=FakeJevJudge(),
        )

    assert exit_info.value.code == 1
    assert "already in progress" in capsys.readouterr().err
    assert fetcher.fetched == []
    assert _count(registered_db, "ingestion_batches") == 0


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
            judge=FakeJevJudge(),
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
def test_reading_text_that_drops_an_approved_quote_keeps_it_versioned(
    registered_db: Engine,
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
    assert before != _PAGE_TEXT
    rules_before = _count(registered_db, "rules")
    llm = FakeExtractionLLM(denver_page_extraction())

    _ = ingest_cli.ingest_and_report(
        _SEEDED_PAGE,
        registered_db,
        fetcher=FakeSourceFetcher(_PAGE_TEXT.encode()),
        reader=PlainTextReader(),
        llm=llm,
        judge=FakeJevJudge(),
    )

    assert len(llm.requests) == 1
    assert _seeded_text(registered_db) == _PAGE_TEXT
    with Session(registered_db) as session:
        kept = session.execute(
            text(
                "SELECT v.source_text FROM source_text_versions v"
                + " JOIN source_documents d ON d.id = v.source_document_id"
                + " WHERE d.url = :u"
            ),
            {"u": _SEEDED_PAGE},
        ).scalars()
        assert list(kept) == [before]
    assert _count(registered_db, "ingestion_batches") == 1
    assert _count(registered_db, "rules") == rules_before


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
            judge=FakeJevJudge(),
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
            judge=FakeJevJudge(),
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


def _no_to_steel_can(state: Mapping[str, str], key: str) -> JevAnswer:
    if "Material: steel can" in state.get("rule", ""):
        return no(state, key)
    return yes(state, key)


@pytest.mark.integration
def test_ingest_prints_quotes_and_reads_failures_first_and_dropped_rules(
    registered_db: Engine,
) -> None:
    extraction = denver_page_extraction()
    invented = ExtractedRule(
        material="lithium battery",
        source_wording="Lithium batteries",
        stated_support="Lithium batteries go in the blue cart on Fridays.",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
    )
    with_invented = Extraction(
        rules=(*extraction.rules, invented),
        aliases=extraction.aliases,
        parents=extraction.parents,
        catch_all=extraction.catch_all,
    )

    printed = _ingest(
        registered_db,
        FakeExtractionLLM(with_invented),
        judge=FakeJevJudge(_no_to_steel_can),
    )

    failed_at = printed.index("Failed rules (1):")
    rules_at = printed.index(f"Rules ({len(extraction.rules) - 1}):")
    dropped_at = printed.index("Dropped rules (1):")
    assert failed_at < rules_at < dropped_at
    failed = printed[failed_at:rules_at]
    assert "steel can" in failed
    assert f"Quote: {_TIN_LINE}" in failed
    assert "Jev: same_meaning no 0.90, accepted_status no 0.90," in failed
    assert "Jev rejected it 3 times" in failed
    kept = printed[rules_at:dropped_at]
    assert "Quote: Aluminum beverage cans" in kept
    assert "Jev: same_meaning yes 0.95" in kept
    dropped = printed[dropped_at:]
    assert (
        "- lithium battery: Lithium batteries go in the blue cart on Fridays."
        in dropped
    )
    catch_all = "If an item is not listed, do not put it in the recycling."
    assert f"Quote: {catch_all}" in printed


def test_a_catch_all_close_to_no_passage_prints_that_none_was_found() -> None:
    batch = IngestionBatch.start_from_source(
        id=IngestionBatchId(uuid.uuid4()),
        registered_source_id=RegisteredSourceId(uuid.uuid4()),
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v1",
        started_at=datetime(2026, 12, 13, 9, 0, tzinfo=UTC),
    ).finish(
        BatchProposals(catch_alls=(CatchAllProposal("Not listed? Trash."),)),
        datetime(2026, 12, 13, 9, 5, tzinfo=UTC),
    )

    printed = ingest_cli.format_batch(batch, DENVER_PAGE)

    assert "  Quote: no passage found" in printed
    assert "None" not in printed


def test_ingest_without_a_jev_key_exits_nonzero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(settings, "anthropic_api_key", "set")
    monkeypatch.setattr(settings, "typesafe_api_key", "")

    with pytest.raises(SystemExit) as exit_info:
        ingest_cli.main(["--source", DENVER_PAGE])

    assert exit_info.value.code == 1
    assert "TYPESAFE_API_KEY" in capsys.readouterr().err
