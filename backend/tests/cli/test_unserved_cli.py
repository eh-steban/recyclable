"""`python -m src.cli unserved`: unserved items and places, most requested
first (AC-51)."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

import src.cli.unserved as unserved_cli
from src.domain.retrieval.unserved_request import (
    UnservedReason,
    UnservedRequest,
)
from src.infra.db.repos.unserved_request_repo import PgUnservedRequestRepo


@pytest.fixture()
def unserved_db(
    db_engine: Engine, clean_db: None, monkeypatch: pytest.MonkeyPatch
) -> Engine:
    _ = clean_db
    monkeypatch.setattr(unserved_cli, "get_engine", lambda: db_engine)
    return db_engine


@pytest.mark.integration
def test_items_and_places_ranked_by_count(
    unserved_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    now = datetime.now(tz=UTC)
    with Session(unserved_db) as session, session.begin():
        repo = PgUnservedRequestRepo(session, now=lambda: now)
        for item, location in (
            ("tinfoyl", "Boulder"),
            ("bubble mailer", "Austin"),
            ("bubble mailer", "Austin"),
            ("bubble mailer", "Boulder"),
            ("bubble mailer", "Austin"),
        ):
            repo.record(
                UnservedRequest(
                    item, location, UnservedReason.UNKNOWN_ITEM, now
                )
            )

    unserved_cli.main([])

    lines = [line.split() for line in capsys.readouterr().out.splitlines()]
    assert lines == [
        ["Items"],
        ["4", "bubble", "mailer"],
        ["1", "tinfoyl"],
        ["Places"],
        ["3", "Austin"],
        ["2", "Boulder"],
    ]


@pytest.mark.integration
def test_control_characters_print_escaped(
    unserved_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    now = datetime.now(tz=UTC)
    with Session(unserved_db) as session, session.begin():
        PgUnservedRequestRepo(session, now=lambda: now).record(
            UnservedRequest(
                "can\x1b[2J", "Boulder", UnservedReason.UNKNOWN_ITEM, now
            )
        )

    unserved_cli.main([])

    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert "can\\x1b[2J" in out
