"""`python -m src.cli places add`: Colorado, then Denver beneath it (AC-92)."""

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

import src.cli.places as places_cli
from src.domain.knowledge_base.jurisdiction import SupportedStatus
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from tests.utils.builders.knowledge_base import make_jurisdiction


@pytest.fixture()
def places_db(
    db_engine: Engine, clean_db: None, monkeypatch: pytest.MonkeyPatch
) -> Engine:
    _ = clean_db
    monkeypatch.setattr(places_cli, "get_engine", lambda: db_engine)
    return db_engine


@pytest.mark.integration
def test_denver_is_linked_beneath_colorado_and_keeps_its_id(
    places_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    denver = make_jurisdiction(slug="denver-co-us", name="Denver")
    with Session(places_db) as session, session.begin():
        PgJurisdictionRepo(session).save(denver)

    places_cli.main(
        ["add", "--slug", "colorado-us", "--name", "Colorado"]
        + ["--type", "state"]
    )
    places_cli.main(
        ["add", "--slug", "denver-co-us", "--name"]
        + ["City and County of Denver", "--type", "city"]
        + ["--parent", "colorado-us"]
    )

    with Session(places_db) as session:
        layers = PgJurisdictionRepo(session).find_layers("denver-co-us")
    assert [p.slug for p in layers] == ["denver-co-us", "colorado-us"]
    assert layers[0].id == denver.id
    assert layers[0].supported_status is SupportedStatus.SUPPORTED
    assert layers[1].supported_status is SupportedStatus.UNSUPPORTED
    assert "beneath Colorado" in capsys.readouterr().out


@pytest.mark.integration
def test_an_unknown_parent_exits_1_and_writes_nothing(
    places_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exited:
        places_cli.main(
            ["add", "--slug", "denver-co-us", "--name", "Denver"]
            + ["--type", "city", "--parent", "colorado-us"]
        )

    assert exited.value.code == 1
    assert "colorado-us" in capsys.readouterr().err
    with Session(places_db) as session:
        assert PgJurisdictionRepo(session).find_by_slug("denver-co-us") is None
