"""Find candidate source pages for a place, sort them and list them.

Usage::

    python -m src.cli discover --place <slug>

Searches the web for the place's recycling pages, reads each through the
target-restricted fetcher (INV-LLM-006), has Opus sort it (official or
not, layer, domain class) and commits the candidates, highest trust
weight first. Nothing is extracted; the owner approves candidates on the
admin page, which registers them as sources. Needs EXA_API_KEY and
ANTHROPIC_API_KEY.
"""

import argparse
import logging
import sys
from datetime import UTC, datetime
from typing import NoReturn, cast

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from src.application.discover_sources import DiscoverSources, DiscoveryTools
from src.config import settings
from src.domain.exceptions import EntityNotFoundError
from src.domain.ingestion.discovery import (
    SearchError,
    SortingError,
    SourceCandidate,
)
from src.infra.db.repos.candidate_repo import PgCandidateRepo
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.session import get_engine
from src.infra.external.candidate_sorter import AnthropicCandidateSorter
from src.infra.external.exa_client import ExaSearch
from src.infra.external.source_fetcher import HttpSourceFetcher
from src.infra.external.source_reader import SourceFormatReader


def _fail(message: str) -> NoReturn:
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(1)


def _format(candidate: SourceCandidate) -> list[str]:
    title = f" -- {candidate.title}" if candidate.title else ""
    sorting = candidate.sorting
    if sorting is None:
        return [
            f"- {candidate.url}{title}",
            f"  Refused: {candidate.refusal}",
        ]
    official = "official" if sorting.official else "not official"
    return [
        f"- {candidate.url}{title}",
        f"  {official}, {sorting.layer} layer, {sorting.domain_class},"
        + f" trust weight {candidate.trust_weight} [{candidate.state}]",
    ]


def discover_and_report(
    place_slug: str, engine: Engine, *, tools: DiscoveryTools
) -> str:
    """Discover, commit and print the candidates; exit 1 on a failure,
    committing nothing."""
    with Session(engine) as session:
        use_case = DiscoverSources(
            jurisdiction_repo=PgJurisdictionRepo(session),
            candidate_repo=PgCandidateRepo(session),
            ingestion_repo=PgIngestionRepo(session),
            tools=tools,
            clock=lambda: datetime.now(tz=UTC),
        )
        try:
            ranked = use_case.execute(place_slug)
        except EntityNotFoundError:
            session.rollback()
            _fail(f"no place has the slug {place_slug}")
        except (SearchError, SortingError) as exc:
            session.rollback()
            _fail(f"discovery failed: {exc}")
        except Exception:
            session.rollback()
            raise
        session.commit()
    lines = [f"Candidates for {place_slug} ({len(ranked)}):"]
    for candidate in ranked:
        lines.extend(_format(candidate))
    report = "\n".join(lines)
    print(report)
    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli discover",
        description="Find and sort candidate sources for a place.",
    )
    _ = parser.add_argument(
        "--place",
        required=True,
        metavar="SLUG",
        help="The place's slug, e.g. denver-co-us.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    if not settings.exa_api_key:
        _fail("EXA_API_KEY is not set; discovery searches with Exa")
    if not settings.anthropic_api_key:
        _fail("ANTHROPIC_API_KEY is not set; the sorter needs it")
    _ = discover_and_report(
        cast(str, args.place),
        get_engine(),
        tools=DiscoveryTools(
            search=ExaSearch(settings.exa_api_key),
            fetcher=HttpSourceFetcher(),
            reader=SourceFormatReader(),
            sorter=AnthropicCandidateSorter.for_api(
                api_key=settings.anthropic_api_key
            ),
        ),
    )
