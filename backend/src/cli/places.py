"""Add a place, optionally beneath a parent place (D40).

Usage::

    python -m src.cli places add --slug <slug> --name <name> \\
        --type city|county|state --help-link <url> [--parent <slug>]

A new place is in the US and unsupported. Adding a slug already stored
keeps its id and supported status and sets its name, type, help link and
parent. A parent that is not stored, or that is the place itself or a
place beneath it, is refused and nothing is written.
"""

import argparse
import logging
import sys
from typing import cast

from sqlalchemy.orm import Session

from src.application.add_place import AddPlace, AddPlaceCommand
from src.domain.exceptions import EntityNotFoundError, PlaceParentLoopError
from src.domain.knowledge_base.jurisdiction import JurisdictionType
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.session import get_engine


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli places",
        description="Manage the places rules belong to.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser(
        "add", help="Add a place, or set a stored place's name and parent."
    )
    _ = add.add_argument("--slug", required=True, metavar="SLUG")
    _ = add.add_argument("--name", required=True, metavar="NAME")
    _ = add.add_argument(
        "--type", required=True, choices=[t.value for t in JurisdictionType]
    )
    _ = add.add_argument(
        "--help-link",
        required=True,
        metavar="URL",
        help="The place's own help page, for items its sources do not name.",
    )
    _ = add.add_argument(
        "--parent",
        metavar="SLUG",
        help="The place whose layer this one sits on, e.g. colorado-us.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    command = AddPlaceCommand(
        slug=cast(str, args.slug),
        name=cast(str, args.name),
        type=JurisdictionType(cast(str, args.type)),
        help_url=cast(str, args.help_link),
        parent_slug=cast(str | None, args.parent),
    )
    try:
        with Session(get_engine()) as session, session.begin():
            repo = PgJurisdictionRepo(session)
            place = AddPlace(jurisdiction_repo=repo).execute(command)
            parent = (
                repo.find_by_id(place.parent_id)
                if place.parent_id is not None
                else None
            )
    except (EntityNotFoundError, PlaceParentLoopError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    beneath = f", beneath {parent.name}" if parent is not None else ""
    print(f"Added {place.name} ({place.slug}, {place.type}{beneath}).")
