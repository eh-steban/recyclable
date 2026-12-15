"""The app's lookup commits each request it does not serve to the
unserved-request log (D66)."""

from collections.abc import Generator

import pytest
from sqlalchemy import Engine, create_engine, delete, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from src.api import deps
from src.application.answer_cache import AnswerCache
from src.infra.db.models.unserved_request import UnservedRequestORM


@pytest.fixture()
def empty_log(
    db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Generator[Engine]:
    monkeypatch.setattr(deps, "get_engine", lambda: db_engine)
    with Session(db_engine) as session, session.begin():
        _ = session.execute(delete(UnservedRequestORM))
    yield db_engine
    with Session(db_engine) as session, session.begin():
        _ = session.execute(delete(UnservedRequestORM))


@pytest.mark.integration
def test_a_refused_lookup_is_committed_to_the_log(empty_log: Engine) -> None:
    with deps.open_look_up_item(AnswerCache()) as look_up:
        _ = look_up.execute("tinfoyl", "1100 Congress Ave, Austin")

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
    monkeypatch.setattr(deps, "get_engine", lambda: single)
    try:
        with deps.open_look_up_item(AnswerCache()) as look_up:
            _ = look_up.execute("tinfoyl", "1100 Congress Ave, Austin")
    finally:
        single.dispose()

    with Session(empty_log) as session:
        items = session.scalars(select(UnservedRequestORM.item)).all()
    assert items == ["tinfoyl"]
