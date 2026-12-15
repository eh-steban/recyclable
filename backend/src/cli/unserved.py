"""List the requests the lookup did not serve, most requested first
(AC-51).

Usage::

    python -m src.cli unserved

Prints each item and each place with how often it went unserved. Records
past 90 days are purged before the list is read (AC-50).
"""

import argparse
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from src.infra.db.repos.unserved_request_repo import PgUnservedRequestRepo
from src.infra.db.session import get_engine


def main(argv: list[str] | None = None) -> None:
    _ = argparse.ArgumentParser(
        prog="python -m src.cli unserved",
        description="List unserved items and places by request count.",
    ).parse_args(argv)
    with Session(get_engine()) as session, session.begin():
        ranked = PgUnservedRequestRepo(
            session, now=lambda: datetime.now(tz=UTC)
        ).ranked()
    for heading, counts in (("Items", ranked.items), ("Places", ranked.places)):
        print(heading)
        for text, count in counts:
            print(f"{count:6d}  {text}")
