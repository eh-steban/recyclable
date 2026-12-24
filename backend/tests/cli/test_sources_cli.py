"""`python -m src.cli sources register`: one row per address (AC-22, AC-23)."""

from typing import cast

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

import src.cli.sources as sources_cli
from src.cli.seed import run_seed
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from tests.utils.builders.knowledge_base import make_jurisdiction

_PAGE = (
    "https://www.denvergov.org/My-Property/Recycle-Compost-Trash/Recycle/"
    + "Accepted-for-Recycling"
)
_FAQ = (
    "https://www.denvergov.org/My-Property/Recycle-Compost-Trash/Recycle/"
    + "Recycling-Service"
)


# The verify-fixture page, stored as a source document under its
# synthetic place on the denver-co-us slug.
_SEEDED_PAGE = "https://synthetic.example.com/recycling-guide"


def _register_argv(
    url: str = _PAGE, region: str = "Colorado", place: str = "denver-co-us"
) -> list[str]:
    return [
        "register",
        "--url",
        url,
        "--place",
        place,
        "--layer",
        "local",
        "--region",
        region,
    ]


def _rows(engine: Engine) -> list[tuple[str, str]]:
    with Session(engine) as session:
        rows = session.execute(
            text("SELECT url, region FROM registered_sources ORDER BY url")
        ).all()
    return [(cast(str, url), cast(str, region)) for url, region in rows]


@pytest.fixture()
def denver_db(
    db_engine: Engine, clean_db: None, monkeypatch: pytest.MonkeyPatch
) -> Engine:
    _ = clean_db
    with Session(db_engine) as session, session.begin():
        run_seed("verify-fixture", session)
    monkeypatch.setattr(sources_cli, "get_engine", lambda: db_engine)
    return db_engine


@pytest.mark.integration
def test_registering_the_same_address_twice_leaves_one_row(
    denver_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    sources_cli.main(_register_argv())
    sources_cli.main(_register_argv(region="Colorado, United States"))

    assert _rows(denver_db) == [(_PAGE, "Colorado, United States")]
    assert "Synthetic Verifier City" in capsys.readouterr().out


@pytest.mark.integration
def test_a_different_address_is_a_new_row(denver_db: Engine) -> None:
    sources_cli.main(_register_argv(url=_PAGE))
    sources_cli.main(_register_argv(url=_FAQ))

    assert [url for url, _ in _rows(denver_db)] == [_PAGE, _FAQ]


@pytest.mark.integration
def test_an_unknown_place_exits_nonzero_and_writes_nothing(
    denver_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = _register_argv()
    argv[argv.index("denver-co-us")] = "atlantis"

    with pytest.raises(SystemExit) as exit_info:
        sources_cli.main(argv)

    assert exit_info.value.code == 1
    assert "atlantis" in capsys.readouterr().err
    assert _rows(denver_db) == []


@pytest.mark.integration
def test_a_malformed_page_range_exits_nonzero(
    denver_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        sources_cli.main([*_register_argv(), "--pages", "106-102"])

    assert exit_info.value.code == 1
    assert "pages" in capsys.readouterr().err
    assert _rows(denver_db) == []


def test_an_unknown_layer_is_refused_by_the_parser() -> None:
    argv = _register_argv()
    argv[argv.index("local")] = "county"

    with pytest.raises(SystemExit) as exit_info:
        sources_cli.main(argv)

    assert exit_info.value.code == 2


@pytest.mark.integration
def test_an_address_stored_under_another_place_exits_nonzero(
    denver_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with Session(denver_db) as session, session.begin():
        PgJurisdictionRepo(session).save(
            make_jurisdiction(name="Boulder", slug="boulder-co-us")
        )

    with pytest.raises(SystemExit) as exit_info:
        sources_cli.main(
            _register_argv(url=_SEEDED_PAGE, place="boulder-co-us")
        )

    assert exit_info.value.code == 1
    assert "Synthetic Verifier City" in capsys.readouterr().err
    assert _rows(denver_db) == []


@pytest.mark.integration
def test_a_drop_off_site_is_registered_as_one(
    denver_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    sources_cli.main([*_register_argv(), "--drop-off"])

    assert "drop-off" in capsys.readouterr().out
    with Session(denver_db) as session:
        source = PgIngestionRepo(session).find_registered_source_by_url(_PAGE)
    assert source is not None
    assert source.drop_off


@pytest.mark.integration
def test_registering_again_marks_a_page_as_set_in_columns(
    denver_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    sources_cli.main(_register_argv())
    sources_cli.main([*_register_argv(), "--in-columns"])

    assert "in columns" in capsys.readouterr().out
    with Session(denver_db) as session:
        source = PgIngestionRepo(session).find_registered_source_by_url(_PAGE)
    assert source is not None
    assert source.in_columns


@pytest.mark.integration
def test_registering_again_without_the_mark_clears_it(
    denver_db: Engine,
) -> None:
    sources_cli.main([*_register_argv(), "--in-columns"])
    sources_cli.main(_register_argv())

    with Session(denver_db) as session:
        source = PgIngestionRepo(session).find_registered_source_by_url(_PAGE)
    assert source is not None
    assert not source.in_columns
