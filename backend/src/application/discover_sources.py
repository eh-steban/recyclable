"""DiscoverSources: find candidate pages for a place and sort each (D4).

Each hit is read through the target-restricted fetcher (INV-LLM-006); a
refused or unreadable address is recorded with its refusal and nothing
read from it is kept (TR-22). The sorter sees the page's text; nothing is
extracted and no candidate becomes a source without approval (AC-97).
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from src.domain.exceptions import EntityNotFoundError
from src.domain.ingestion.candidate_repo import CandidateRepo
from src.domain.ingestion.discovery import (
    CandidateSorter,
    SearchHit,
    SortRequest,
    SourceCandidate,
    SourceSearch,
    rank,
)
from src.domain.ingestion.ingestion_repo import IngestionRepo
from src.domain.ingestion.source_fetcher import (
    FetchError,
    SourceFetcher,
    SourceReader,
    UnreadableSourceError,
)
from src.domain.knowledge_base.jurisdiction import Jurisdiction
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DiscoveryTools:
    search: SourceSearch
    fetcher: SourceFetcher
    reader: SourceReader
    sorter: CandidateSorter


class DiscoverSources:
    _jurisdiction_repo: JurisdictionRepo
    _candidate_repo: CandidateRepo
    _ingestion_repo: IngestionRepo
    _tools: DiscoveryTools
    _clock: Callable[[], datetime]

    def __init__(
        self,
        *,
        jurisdiction_repo: JurisdictionRepo,
        candidate_repo: CandidateRepo,
        ingestion_repo: IngestionRepo,
        tools: DiscoveryTools,
        clock: Callable[[], datetime],
    ) -> None:
        self._jurisdiction_repo = jurisdiction_repo
        self._candidate_repo = candidate_repo
        self._ingestion_repo = ingestion_repo
        self._tools = tools
        self._clock = clock

    def execute(self, place_slug: str) -> list[SourceCandidate]:
        """The place's candidates, ranked, with this run's hits added."""
        layers = self._jurisdiction_repo.find_layers(place_slug)
        if not layers:
            raise EntityNotFoundError("Jurisdiction", place_slug)
        place = layers[0]
        display = ", ".join(layer.name for layer in layers)
        started = time.monotonic()
        hits = self._tools.search.search(
            f"{display} recycling: what is accepted and how to recycle it"
        )
        known = {c.url for c in self._candidate_repo.find_candidates(place.id)}
        added = 0
        for hit in hits:
            if hit.url in known or not self._is_new_address(hit.url):
                continue
            known.add(hit.url)
            self._candidate_repo.save_candidate(
                self._candidate(place, display, hit)
            )
            added += 1
        logger.info(
            "discover_sources: place=%s hits=%d added=%d duration_s=%.1f",
            place.slug,
            len(hits),
            added,
            time.monotonic() - started,
        )
        return rank(self._candidate_repo.find_candidates(place.id))

    def _is_new_address(self, url: str) -> bool:
        if not url.startswith(("http://", "https://")):
            logger.warning("discover_sources: skipping non-http hit %s", url)
            return False
        return self._ingestion_repo.find_registered_source_by_url(url) is None

    def _candidate(
        self, place: Jurisdiction, display: str, hit: SearchHit
    ) -> SourceCandidate:
        candidate_id = self._candidate_repo.next_candidate_id()
        try:
            fetched = self._tools.fetcher.fetch(hit.url)
            reading = self._tools.reader.read(fetched)
        except (FetchError, UnreadableSourceError) as exc:
            logger.warning(
                "discover_sources: refused url=%s reason=%s", hit.url, exc
            )
            return SourceCandidate.refused(
                id=candidate_id,
                jurisdiction_id=place.id,
                url=hit.url,
                title=hit.title,
                refusal=str(exc) or type(exc).__name__,
                found_at=self._clock(),
            )
        title = reading.title or hit.title
        sorting = self._tools.sorter.sort(
            SortRequest(
                place=display, url=hit.url, title=title, text=reading.text
            )
        )
        return SourceCandidate.listed(
            id=candidate_id,
            jurisdiction_id=place.id,
            url=hit.url,
            title=title,
            sorting=sorting,
            found_at=self._clock(),
        )
