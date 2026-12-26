"""Propose aliases on stored materials, as a pending batch.

Usage::

    python -m src.cli aliases propose --material <slug> \\
        --alias "soiled gift box" --reason "<why it is handled the same way>"
    python -m src.cli aliases suggest --items <file> --place Denver

`propose` stores one alias of the owner's, which no model reads (D73).
`suggest` reads a file of everyday items, one per line, and asks the
extraction model which stored material each one the place's lookup misses
names; Jev reads each answer (AC-96). It is billed: one extraction call and
one Jev call per alias. Either way the owner approves the batch on the admin
page, marking an alias as an analogy when it is one (D72). A refused command
writes nothing.
"""

import argparse
import logging
import sys
from pathlib import Path
from typing import NoReturn, cast

from sqlalchemy.orm import Session

from src.api.deps import open_look_up_item
from src.application.answer_cache import AnswerCache
from src.application.listed_items import ListedItems, PlaceNotSettledError
from src.application.propose_demand_aliases import ProposeDemandAliases
from src.application.propose_owner_alias import ProposeOwnerAlias
from src.cli.ingest import choose_model
from src.config import settings
from src.domain.exceptions import EntityNotFoundError
from src.domain.ingestion.extraction_llm import ExtractionError, ExtractionLLM
from src.domain.ingestion.jev import JevJudge, JevUnavailable
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.material_repo import PgMaterialRepo
from src.infra.db.repos.rule_repo import PgRuleRepo
from src.infra.db.session import get_engine
from src.infra.external.extraction_client import AnthropicExtractionClient
from src.infra.external.jev_client import TypesafeJevClient


def _fail(message: str) -> NoReturn:
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(1)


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
    suggest = commands.add_parser(
        "suggest", help="Propose aliases for a list of everyday items."
    )
    _ = suggest.add_argument(
        "--items",
        required=True,
        type=Path,
        metavar="FILE",
        help="One item per line, as people type it.",
    )
    _ = suggest.add_argument(
        "--place",
        required=True,
        metavar="TEXT",
        help="The city or ZIP whose lookup the items are tried on.",
    )
    return parser


def suggest(
    items: list[str], place: str, *, llm: ExtractionLLM, judge: JevJudge
) -> str:
    """Store the suggested aliases; say what was stored."""
    with (
        open_look_up_item(AnswerCache(), record_unserved=False) as look_up,
        Session(get_engine()) as session,
        session.begin(),
    ):
        batch = ProposeDemandAliases(
            log=ListedItems(items, place, look_up.execute),
            material_repo=PgMaterialRepo(session),
            rule_repo=PgRuleRepo(session),
            ingestion_repo=PgIngestionRepo(session),
            llm=llm,
            judge=judge,
        ).execute()
    if batch is None:
        return "No unmatched item names a stored material; nothing proposed."
    return (
        f"Proposed batch {batch.id} with {len(batch.aliases)} aliases;"
        + " approve it on the admin page."
    )


def _suggest(path: Path, place: str) -> None:
    if not settings.anthropic_api_key:
        _fail("ANTHROPIC_API_KEY is not set; suggesting aliases needs it")
    if not settings.typesafe_api_key:
        _fail("TYPESAFE_API_KEY is not set; Jev reads every alias")
    try:
        text = path.read_text(encoding="utf-8")
        items = [line.strip() for line in text.splitlines() if line.strip()]
        print(
            suggest(
                items,
                place,
                llm=AnthropicExtractionClient.for_api(
                    api_key=settings.anthropic_api_key,
                    model_id=choose_model(),
                ),
                judge=TypesafeJevClient(settings.typesafe_api_key),
            )
        )
    except (
        OSError,
        ExtractionError,
        JevUnavailable,
        PlaceNotSettledError,
    ) as exc:
        _fail(str(exc))


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    if cast(str, args.command) == "suggest":
        _suggest(cast(Path, args.items), cast(str, args.place))
        return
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
        _fail(str(exc))

    print(f"Proposed batch {batch.id}; approve it on the admin page.")
