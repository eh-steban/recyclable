"""Export the approved data to a file, or load such a file (D39).

Usage::

    python -m src.cli export-approved --out approved/knowledge-base.json
    python -m src.cli load-approved --file approved/knowledge-base.json
    python -m src.cli load-approved --file ... --replace

The export holds only what approval wrote; the file is never edited by
hand. Loading only inserts: rows already stored are left as they are,
and a file holding a rule without its extraction record or source loads
nothing (TR-15, TR-16, TR-17). With no file, loading warns and exits 0, so
a fresh worktree still starts; `--replace` fails instead.

`--replace` puts the file in place of the stored data, on a hosted copy only
(D103).
"""

import argparse
import logging
import sys
from pathlib import Path
from typing import NoReturn, cast

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from src.application.approved_data import (
    ApprovedDataError,
    ApprovedDataRepos,
    ExportApprovedData,
    LoadApprovedData,
    LoadCounts,
    parse_approved_data,
)
from src.config import settings
from src.infra.db.approved_data_tables import (
    clear_approved_data,
    holds_review_history,
)
from src.infra.db.repos.catch_all_repo import PgCatchAllRepo
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.material_repo import PgMaterialRepo
from src.infra.db.repos.rule_repo import PgRuleRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from src.infra.db.session import get_engine

__all__ = [
    "ApprovedDataError",
    "approved_data_repos",
    "export_approved",
    "export_main",
    "load_approved",
    "load_main",
]

logger = logging.getLogger(__name__)


def approved_data_repos(session: Session) -> ApprovedDataRepos:
    return ApprovedDataRepos(
        jurisdictions=PgJurisdictionRepo(session),
        sources=PgSourceDocumentRepo(session),
        ingestion=PgIngestionRepo(session),
        materials=PgMaterialRepo(session),
        rules=PgRuleRepo(session),
        catch_alls=PgCatchAllRepo(session),
    )


def export_approved(engine: Engine, out: Path) -> None:
    with Session(engine) as session:
        data = ExportApprovedData(approved_data_repos(session)).execute()
    out.parent.mkdir(parents=True, exist_ok=True)
    _ = out.write_text(data.model_dump_json(indent=2) + "\n", encoding="utf-8")
    logger.info("export_approved: wrote %s", out)


def load_approved(
    engine: Engine, path: Path, *, replace: bool = False
) -> LoadCounts:
    """Load the file in one transaction, first emptying the knowledge base
    when `replace`; raise ApprovedDataError, writing nothing, when the file
    or the replacement is refused."""
    data = parse_approved_data(path.read_text(encoding="utf-8"))
    if replace and not settings.hosted_copy:
        raise ApprovedDataError(
            "HOSTED_COPY is not set, so this may be the database the owner"
            + " reviews in; its data is not replaced"
        )
    if replace and settings.admin_enabled:
        raise ApprovedDataError(
            "ADMIN_ENABLED is set, so this is not a hosted copy;"
            + " its data is not replaced"
        )
    if replace and not data.rules:
        raise ApprovedDataError(f"{path} holds no rules; nothing is replaced")
    with Session(engine) as session, session.begin():
        if replace:
            if holds_review_history(session):
                raise ApprovedDataError(
                    "rules were reviewed in this database, so it is not a"
                    + " hosted copy; its data is not replaced"
                )
            clear_approved_data(session)
        return LoadApprovedData(approved_data_repos(session)).execute(data)


def _fail(message: str) -> NoReturn:
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(1)


def _logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )


def export_main(
    argv: list[str] | None = None, *, engine: Engine | None = None
) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli export-approved",
        description="Write the approved data to a file.",
    )
    _ = parser.add_argument("--out", required=True, metavar="FILE")
    args = parser.parse_args(argv)
    _logging()
    out = Path(cast(str, args.out))
    try:
        export_approved(engine or get_engine(), out)
    except ApprovedDataError as exc:
        _fail(str(exc))
    print(f"Exported the approved data to {out}")


def load_main(
    argv: list[str] | None = None, *, engine: Engine | None = None
) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli load-approved",
        description="Load an approved-data file.",
    )
    _ = parser.add_argument("--file", required=True, metavar="FILE")
    _ = parser.add_argument(
        "--replace",
        action="store_true",
        help="replace the stored data with the file's (hosted copy only)",
    )
    args = parser.parse_args(argv)
    _logging()
    path = Path(cast(str, args.file))
    replace = cast(bool, args.replace)
    if replace and not path.exists():
        _fail(f"no approved-data file at {path}; nothing is replaced")
    if not path.exists():
        logger.warning(
            "load_approved: no approved-data file at %s; nothing loaded,"
            + " the knowledge base stays empty until an export is committed",
            path,
        )
        return
    if not path.is_file():
        _fail(f"{path} is not an approved-data file")
    try:
        counts = load_approved(engine or get_engine(), path, replace=replace)
    except ApprovedDataError as exc:
        _fail(str(exc))
    written = ", ".join(f"{k} {v}" for k, v in sorted(counts.written.items()))
    print(f"Loaded {path}: {written or 'nothing new'}")
