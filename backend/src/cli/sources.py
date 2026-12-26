"""Register a source for ingestion.

Usage::

    python -m src.cli sources register --url <url> --place <slug> \\
        --layer state|local --region <name> [--pages 102-106] \\
        [--drop-off] [--in-columns]

`--region` names the larger place the registered place sits in --
"Colorado" for Denver's pages, "United States" for Colorado's state list
-- and the extraction prompt joins it to the place's name. Registering an
address again updates its place, layer, region, pages and marks, so a mark
left out is cleared; an address whose source document belongs to another
place is refused.
"""

import argparse
import logging
import sys
from typing import cast

from sqlalchemy.orm import Session

from src.application.register_source import (
    RegisterSource,
    RegisterSourceCommand,
)
from src.domain.exceptions import (
    EntityNotFoundError,
    SourceDocumentPlaceConflictError,
    SourceLayerPlaceError,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    SourceLayer,
)
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from src.infra.db.session import get_engine


def run_register(
    command: RegisterSourceCommand, session: Session
) -> RegisteredSource:
    """Register within the caller's transaction; the caller commits."""
    use_case = RegisterSource(
        jurisdiction_repo=PgJurisdictionRepo(session),
        ingestion_repo=PgIngestionRepo(session),
        source_repo=PgSourceDocumentRepo(session),
    )
    return use_case.execute(command)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli sources",
        description="Manage the sources ingestion reads.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    register = commands.add_parser(
        "register", help="Register an address for a place and layer."
    )
    _ = register.add_argument("--url", required=True, metavar="URL")
    _ = register.add_argument(
        "--place",
        required=True,
        metavar="SLUG",
        help="The place's slug, e.g. denver-co-us.",
    )
    _ = register.add_argument(
        "--layer", required=True, choices=[layer.value for layer in SourceLayer]
    )
    _ = register.add_argument(
        "--region",
        required=True,
        metavar="NAME",
        help="The larger place the place sits in, e.g. Colorado.",
    )
    _ = register.add_argument(
        "--pages",
        metavar="FIRST-LAST",
        help="For a PDF, the pages to read, e.g. 102-106.",
    )
    _ = register.add_argument(
        "--drop-off",
        action="store_true",
        help="The page is about a site people take their recycling to;"
        + " leave it out where the city also collects at the curb.",
    )
    _ = register.add_argument(
        "--in-columns",
        action="store_true",
        help="The PDF sets its lists side by side; leave it out where it"
        + " has a table with no lines drawn, whose rows would be parted."
        + " Check the text read: an item can land under the wrong heading.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    try:
        command = RegisterSourceCommand(
            url=cast(str, args.url),
            place_slug=cast(str, args.place),
            layer=SourceLayer(cast(str, args.layer)),
            region=cast(str, args.region),
            pages=cast(str | None, args.pages),
            drop_off=cast(bool, args.drop_off),
            in_columns=cast(bool, args.in_columns),
        )
        with Session(get_engine()) as session, session.begin():
            source = run_register(command, session)
            place = PgJurisdictionRepo(session).find_by_id(
                source.jurisdiction_id
            )
    except (
        EntityNotFoundError,
        SourceDocumentPlaceConflictError,
        SourceLayerPlaceError,
        ValueError,
    ) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    place_name = place.name if place is not None else command.place_slug
    pages = f", pages {source.pages}" if source.pages else ""
    drop_off = ", drop-off" if source.drop_off else ""
    in_columns = ", in columns" if source.in_columns else ""
    print(
        f"Registered {source.url} for {place_name}, {source.region}"
        + f" ({source.layer} layer{pages}{drop_off}{in_columns})."
    )
