"""Export the reviewed drop-off list, or load it into a hosted copy (D112).

Usage::

    python -m src.cli export-drop-off --out approved/drop-off-list.json
    python -m src.cli load-drop-off --file ... [--dry-run]

The export leaves out the places the owner marked wrong, and the owner's
notes. Loading replaces the stored list, on a hosted copy only (D103).
"""

import argparse
import json
import sys
from pathlib import Path
from typing import NoReturn, cast

from pydantic import ValidationError
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from src.config import settings
from src.domain.drop_off.site import SiteDirectory
from src.infra.db.repos.drop_off_list_repo import PgDropOffListRepo
from src.infra.db.session import get_engine
from src.infra.places.census_places import PlacesFileError
from src.infra.places.place_reviews import load_reviewed_sites
from src.infra.places.site_directory_json import from_json, to_json


def _fail(message: str) -> NoReturn:
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(1)


def _described(directory: SiteDirectory) -> str:
    count = len(directory.sites) + len(directory.pickups)
    state = "all reviewed" if directory.reviewed else "NOT all reviewed"
    return f"{count} drop-off places and pickups, {state}"


def export_main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli export-drop-off",
        description="Write the reviewed drop-off list to a file.",
    )
    _ = parser.add_argument("--out", required=True, metavar="FILE")
    out = Path(cast(str, parser.parse_args(argv).out))
    try:
        directory = load_reviewed_sites()
    except PlacesFileError as exc:
        _fail(str(exc))
    out.parent.mkdir(parents=True, exist_ok=True)
    _ = out.write_text(
        json.dumps(to_json(directory), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Exported {_described(directory)}")


def load_main(
    argv: list[str] | None = None, *, engine: Engine | None = None
) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli load-drop-off",
        description="Replace a hosted copy's drop-off list.",
    )
    _ = parser.add_argument("--file", required=True, metavar="FILE")
    _ = parser.add_argument(
        "--dry-run",
        action="store_true",
        help="check the file and the database, and write nothing",
    )
    args = parser.parse_args(argv)
    path = Path(cast(str, args.file))
    dry_run = cast(bool, args.dry_run)
    if not settings.hosted_copy or settings.admin_enabled:
        _fail("this is not a hosted copy; its drop-off list is not replaced")
    try:
        directory = from_json(
            cast(object, json.loads(path.read_text(encoding="utf-8")))
        )
    except (OSError, ValueError, ValidationError) as exc:
        _fail(f"cannot read the drop-off list {path}: {exc}")
    if not directory.sites:
        _fail(f"{path} holds no places; nothing is replaced")
    with Session(engine or get_engine()) as session, session.begin():
        PgDropOffListRepo(session).replace(directory)
        if dry_run:
            session.rollback()
    done = "Would load" if dry_run else "Loaded"
    print(f"{done} {_described(directory)}")
