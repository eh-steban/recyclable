"""Add a step one page states to the pending rules of its city's other pages.

Usage::

    python -m src.cli steps borrow --from <page url> \\
        --quote "Please ensure all containers are empty." \\
        --covers container --unless empty

No model is called. The quote must be on the page word for word, and is
shown with that page as its source (D66). The owner approves the changed
rules on the admin page.
"""

import argparse
import logging
import sys
from typing import cast

from sqlalchemy.orm import Session

from src.application.borrow_step import BorrowStep
from src.domain.exceptions import EntityNotFoundError
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from src.infra.db.session import get_engine


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli steps",
        description="Share one page's steps with its city's other pages.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    borrow = commands.add_parser(
        "borrow", help="Add one page's line to other pages' pending rules."
    )
    _ = borrow.add_argument("--from", dest="url", required=True, metavar="URL")
    _ = borrow.add_argument("--quote", required=True, metavar="TEXT")
    _ = borrow.add_argument(
        "--covers",
        required=True,
        action="append",
        metavar="ITEM",
        help="An item or class the line is about; may be repeated.",
    )
    _ = borrow.add_argument(
        "--unless",
        metavar="WORDS",
        help="Skip a rule with a step that already says these words.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    try:
        with Session(get_engine()) as session, session.begin():
            changed = BorrowStep(
                ingestion_repo=PgIngestionRepo(session),
                source_repo=PgSourceDocumentRepo(session),
            ).execute(
                cast(str, args.url),
                cast(str, args.quote),
                cast(list[str], args.covers),
                cast(str | None, args.unless),
            )
    except (EntityNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    for batch in changed:
        print(f"Batch {batch.batch_id}:")
        for rule in batch.rules:
            which = f" ({rule.qualifier})" if rule.qualifier else ""
            print(f"  {rule.material}{which}")
    if changed:
        print("Reload the review page before approving these batches.")
    else:
        print("No pending rule needed the step.")
