"""`python -m src.cli steps borrow`: refused, and nothing written, when the
page is not stored (D66)."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

import src.cli.steps as steps_cli
from src.domain.ingestion.proposals import (
    BatchProposals,
    IngestionBatch,
    ProposedStep,
    RuleProposal,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    SourceLayer,
)
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_source_document,
)


@pytest.mark.integration
def test_a_page_not_stored_exits_1(
    db_engine: Engine,
    clean_db: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _ = clean_db
    monkeypatch.setattr(steps_cli, "get_engine", lambda: db_engine)

    with pytest.raises(SystemExit) as exited:
        steps_cli.main(
            ["borrow", "--from", "https://denver.gov/faq"]
            + ["--quote", "Empty it.", "--covers", "container"]
        )

    assert exited.value.code == 1
    assert "Error:" in capsys.readouterr().err


@pytest.mark.integration
def test_a_borrowed_step_is_stored_on_the_pending_rule(
    db_engine: Engine,
    clean_db: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _ = clean_db
    monkeypatch.setattr(steps_cli, "get_engine", lambda: db_engine)
    denver = make_jurisdiction()
    faq, listed = "https://denver.gov/faq", "https://denver.gov/list"
    with Session(db_engine) as session, session.begin():
        PgJurisdictionRepo(session).save(denver)
        sources, ingestion = (
            PgSourceDocumentRepo(session),
            PgIngestionRepo(session),
        )
        for url in (faq, listed):
            sources.save(
                make_source_document(
                    jurisdiction_id=denver.id, url=url, source_text="Empty it."
                )
            )
        page = RegisteredSource(
            id=ingestion.next_registered_source_id(),
            url=listed,
            jurisdiction_id=denver.id,
            layer=SourceLayer.LOCAL,
            region="Colorado",
        )
        ingestion.save_registered_source(page)
        jar = RuleProposal(
            material="glass jar",
            source_wording="Glass jars",
            stated_support="Glass jars",
            accepted_status=AcceptedStatus.ACCEPTED,
            disposition=Disposition.CURBSIDE_RECYCLE,
            quote="Glass jars",
        )
        at = datetime(2026, 12, 23, tzinfo=UTC)
        batch = IngestionBatch.start_from_source(
            id=ingestion.next_batch_id(),
            registered_source_id=page.id,
            model_id="claude-opus-5-5",
            prompt_version="extract_rules_v2",
            started_at=at,
        ).finish(BatchProposals(rules=(jar,)), at)
        ingestion.save_batch(batch)

    steps_cli.main(
        ["borrow", "--from", faq, "--quote", "Empty it."]
        + ["--covers", "container"]
    )

    assert "glass jar" in capsys.readouterr().out
    with Session(db_engine) as session:
        stored = PgIngestionRepo(session).find_batch(batch.id)
    assert stored is not None
    assert stored.rules[0].steps == (
        ProposedStep("Empty it.", "Empty it.", source_url=faq),
    )
