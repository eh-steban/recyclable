"""`python -m src.cli aliases`: one owner alias (D73), or suggestions for
a list of everyday items, as a pending batch."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

import src.api.deps as deps
import src.cli.aliases as aliases_cli
from src.config import settings
from src.domain.ingestion.extraction_llm import MissMaterial
from src.domain.ingestion.proposals import AliasProposalState, BatchOrigin
from src.domain.retrieval.unserved_request import UnservedRanking
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.material_repo import PgMaterialRepo
from src.infra.db.repos.rule_repo import PgRuleRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from src.infra.db.repos.unserved_request_repo import PgUnservedRequestRepo
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_material,
    make_rule,
    make_source_document,
)
from tests.utils.fakes.extraction_llm import FakeExtractionLLM
from tests.utils.fakes.jev_judge import FakeJevJudge


@pytest.fixture()
def aliases_db(
    db_engine: Engine, clean_db: None, monkeypatch: pytest.MonkeyPatch
) -> Engine:
    _ = clean_db
    monkeypatch.setattr(aliases_cli, "get_engine", lambda: db_engine)
    return db_engine


@pytest.mark.integration
def test_propose_stores_a_pending_demand_batch(
    aliases_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with Session(aliases_db) as session, session.begin():
        PgMaterialRepo(session).save(
            make_material(slug="pizza-box", canonical_name="pizza box")
        )

    aliases_cli.main(
        ["propose", "--material", "pizza-box", "--alias", "soiled gift box"]
        + ["--reason", "cut out the soiled part, as a pizza box"]
    )

    with Session(aliases_db) as session:
        [batch] = PgIngestionRepo(session).find_batches()
    assert batch.origin is BatchOrigin.DEMAND
    assert batch.prompt_version == "owner_alias"
    [alias] = batch.aliases
    assert (alias.material, alias.alias) == ("pizza box", "soiled gift box")
    assert alias.state is AliasProposalState.PENDING
    assert str(batch.id) in capsys.readouterr().out


@pytest.mark.integration
def test_unknown_slug_exits_1_and_writes_nothing(
    aliases_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exited:
        aliases_cli.main(
            ["propose", "--material", "pizza-box", "--alias", "gift box"]
            + ["--reason", "as pizza"]
        )

    assert exited.value.code == 1
    assert "Error:" in capsys.readouterr().err
    with Session(aliases_db) as session:
        assert PgIngestionRepo(session).find_batches() == []


@pytest.mark.integration
def test_suggest_proposes_only_the_items_the_place_misses(
    aliases_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(deps, "get_engine", lambda: aliases_db)
    place = make_jurisdiction(slug="denver-co-us", name="Denver")
    page = make_source_document(jurisdiction_id=place.id)
    can = make_material(slug="aluminum-can", canonical_name="aluminum can")
    with Session(aliases_db) as session, session.begin():
        PgJurisdictionRepo(session).save(place)
        PgSourceDocumentRepo(session).save(page)
        PgMaterialRepo(session).save(can)
        PgRuleRepo(session).save(
            make_rule(
                jurisdiction_id=place.id,
                material_id=can.id,
                source_document_id=page.id,
            )
        )
    llm = FakeExtractionLLM(
        namings=(MissMaterial("soda tin", "aluminum-can", "a drink can"),)
    )

    said = aliases_cli.suggest(
        ["aluminum can", "soda tin"], "Denver", llm=llm, judge=FakeJevJudge()
    )

    [request] = llm.demand_requests
    assert [miss.item for miss in request.misses] == ["soda tin"]
    with Session(aliases_db) as session:
        [batch] = PgIngestionRepo(session).find_batches()
        assert PgUnservedRequestRepo(
            session, now=lambda: datetime.now(tz=UTC)
        ).ranked() == UnservedRanking((), ())
    assert [a.alias for a in batch.aliases] == ["soda tin"]
    assert str(batch.id) in said


def test_suggest_without_a_key_exits_before_any_call(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(settings, "anthropic_api_key", "")

    with pytest.raises(SystemExit):
        aliases_cli.main(
            ["suggest", "--items", str(tmp_path / "none"), "--place", "Denver"]
        )

    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err
