"""The app's lookup commits each request it does not serve to the
unserved-request log (D66)."""

import threading
from collections.abc import Generator

import pytest
from sqlalchemy import Engine, create_engine, delete, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from src import wiring
from src.application.answer_cache import AnswerCache
from src.config import settings
from src.domain.retrieval.evaluated_answer import NoEvaluation
from src.domain.retrieval.unserved_request import UnservedRequest
from src.infra.db import session as db_session
from src.infra.db.models.unserved_request import UnservedRequestORM
from src.infra.db.repos.unserved_request_repo import PgUnservedRequestRepo


@pytest.fixture()
def empty_log(
    db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Generator[Engine]:
    monkeypatch.setattr(wiring, "get_engine", lambda: db_engine)
    with Session(db_engine) as session, session.begin():
        _ = session.execute(delete(UnservedRequestORM))
    yield db_engine
    wiring.unserved_writes.flush()
    with Session(db_engine) as session, session.begin():
        _ = session.execute(delete(UnservedRequestORM))


@pytest.mark.integration
def test_a_refused_lookup_is_committed_to_the_log(empty_log: Engine) -> None:
    with wiring.open_look_up_item(AnswerCache()) as look_up:
        _ = look_up.execute("tinfoyl", "1100 Congress Ave, Austin")

    wiring.unserved_writes.flush()
    with Session(empty_log) as session:
        rows = session.execute(
            select(
                UnservedRequestORM.item,
                UnservedRequestORM.location,
                UnservedRequestORM.reason,
            )
        ).all()
    assert [tuple(row) for row in rows] == [
        ("tinfoyl", "Austin", "unsupported_location")
    ]


@pytest.mark.integration
def test_a_refused_lookup_is_logged_on_a_one_connection_pool(
    empty_log: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    single = create_engine(
        empty_log.url,
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        pool_timeout=1,
    )
    monkeypatch.setattr(wiring, "get_engine", lambda: single)
    try:
        with wiring.open_look_up_item(AnswerCache()) as look_up:
            _ = look_up.execute("tinfoyl", "1100 Congress Ave, Austin")
        wiring.unserved_writes.flush()
    finally:
        single.dispose()

    wiring.unserved_writes.flush()
    with Session(empty_log) as session:
        items = session.scalars(select(UnservedRequestORM.item)).all()
    assert items == ["tinfoyl"]


@pytest.mark.integration
def test_a_log_that_cannot_be_written_does_not_lose_the_answer(
    empty_log: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _ = empty_log

    def fail(_self: PgUnservedRequestRepo, _request: UnservedRequest) -> None:
        raise OperationalError("insert", {}, Exception("disk full"))

    monkeypatch.setattr(PgUnservedRequestRepo, "record", fail)

    with wiring.open_look_up_item(AnswerCache()) as look_up:
        lookup = look_up.execute("tinfoyl", "Austin, TX")

    assert isinstance(lookup.outcome, NoEvaluation)
    wiring.unserved_writes.flush()
    assert "unserved-log failed" in caplog.text


@pytest.mark.integration
def test_the_caller_does_not_wait_for_the_log(
    empty_log: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ = empty_log
    answered = threading.Event()
    in_time: list[bool] = []

    def slow(_self: PgUnservedRequestRepo, _request: UnservedRequest) -> None:
        in_time.append(answered.wait(5))

    monkeypatch.setattr(PgUnservedRequestRepo, "record", slow)
    with wiring.open_look_up_item(AnswerCache()) as look_up:
        _ = look_up.execute("tinfoyl", "Austin, TX")
    answered.set()
    wiring.unserved_writes.flush()

    assert in_time == [True]


@pytest.mark.integration
def test_control_characters_are_read_as_spaces(empty_log: Engine) -> None:
    with wiring.open_look_up_item(AnswerCache()) as look_up:
        _ = look_up.execute("tin\x00foyl\ud800", "Austin\x00, TX")

    wiring.unserved_writes.flush()
    with Session(empty_log) as session:
        items = session.scalars(select(UnservedRequestORM.item)).all()
    assert items == ["tin foyl "]


def test_the_engine_hides_what_a_failing_statement_was_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(db_session, "_engine", None)
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://x/x")

    engine = db_session.get_engine()

    assert engine.hide_parameters
