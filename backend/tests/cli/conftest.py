"""Shared fixtures for CLI integration tests.

All tests in this package require a live Postgres connection.  If the
database is unreachable the tests are skipped (not failed) via the
``db_engine`` fixture from the root conftest.

Each test that needs a clean slate calls the ``clean_db`` fixture, which
truncates the relevant tables inside a savepoint-protected block.  This
avoids the cost of a full migration round-trip per test.
"""

from collections.abc import Callable, Generator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

# Tables listed in FK-safe truncation order (children before parents).
_TRUNCATE_TABLES = [
    "unserved_requests",
    "catch_all_lines",
    "source_text_versions",
    "catch_all_proposals",
    "parent_material_proposals",
    "alias_proposals",
    "rule_proposals",
    "ingestion_batches",
    "discovery_candidates",
    "registered_sources",
    "answer_audit_records",
    "regression_cases",
    "rules",
    "material_aliases",
    "source_documents",
    "materials",
    "jurisdictions",
]


def _truncate(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        for table in _TRUNCATE_TABLES:
            _ = session.execute(text(f"TRUNCATE TABLE {table} CASCADE"))


@pytest.fixture()
def clean_db(db_engine: Engine) -> Generator[None]:
    """Truncate all seed tables before (and after) each test."""
    _truncate(db_engine)
    yield
    # Post-test cleanup keeps the DB clean for the next test in the suite.
    _truncate(db_engine)


@pytest.fixture()
def truncate_all(db_engine: Engine, clean_db: None) -> Callable[[], None]:
    """Empty every seed table mid-test, as a fresh database would be."""
    _ = clean_db
    return lambda: _truncate(db_engine)
