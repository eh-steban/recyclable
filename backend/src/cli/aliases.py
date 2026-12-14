"""Propose one alias on a stored material, as a pending batch (D73).

Usage::

    python -m src.cli aliases propose --material <slug> \\
        --alias "soiled gift box" --reason "<why it is handled the same way>"

No model reads the alias. The owner approves the batch on the admin
page, marking the alias as an analogy when it is one (D72). A slug that
names no stored material, or a blank alias or reason, is refused and
nothing is written.
"""

import argparse
import logging
import sys
from typing import cast

from sqlalchemy.orm import Session

from src.application.propose_owner_alias import ProposeOwnerAlias
from src.domain.exceptions import EntityNotFoundError
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.material_repo import PgMaterialRepo
from src.infra.db.session import get_engine


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli aliases",
        description="Propose material aliases for the owner to approve.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    propose = commands.add_parser(
        "propose", help="Propose one alias on a stored material."
    )
    _ = propose.add_argument("--material", required=True, metavar="SLUG")
    _ = propose.add_argument("--alias", required=True, metavar="TEXT")
    _ = propose.add_argument(
        "--reason",
        required=True,
        metavar="TEXT",
        help="Why the item is handled as the material is.",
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
            batch = ProposeOwnerAlias(
                material_repo=PgMaterialRepo(session),
                ingestion_repo=PgIngestionRepo(session),
            ).execute(
                cast(str, args.material),
                cast(str, args.alias),
                cast(str, args.reason),
            )
    except (EntityNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Proposed batch {batch.id}; approve it on the admin page.")
