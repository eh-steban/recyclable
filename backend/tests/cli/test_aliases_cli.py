"""`python -m src.cli aliases propose`: one owner alias as a pending batch
(D73)."""

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

import src.cli.aliases as aliases_cli
from src.domain.ingestion.proposals import AliasProposalState, BatchOrigin
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.material_repo import PgMaterialRepo
from tests.utils.builders.knowledge_base import make_material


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
