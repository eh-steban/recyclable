"""DiscoverSources: candidates found, read through the fetcher, sorted and
weighted, never extracted (AC-97, AC-99, AC-101, TR-22)."""

import uuid
from datetime import UTC, datetime
from typing import final
from unittest.mock import patch

import pytest

from src.application.discover_sources import DiscoverSources, DiscoveryTools
from src.domain.exceptions import EntityNotFoundError
from src.domain.ingestion.discovery import (
    CandidateSorting,
    CandidateState,
    DomainClass,
    SearchHit,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    RegisteredSourceId,
    SourceLayer,
)
from src.domain.ingestion.source_fetcher import FetchError, SourceFetcher
from src.domain.knowledge_base.jurisdiction import JurisdictionType
from src.infra.external.source_fetcher import HttpSourceFetcher
from tests.utils.builders.knowledge_base import make_jurisdiction
from tests.utils.fakes.discovery import (
    FakeCandidateSorter,
    FakeSourceSearch,
    MemCandidateRepo,
)
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.source_fetcher import FakeSourceFetcher, PlainTextReader

_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_GOV = "https://www.denvergov.org/recycle"
_HAULER = "https://www.alpinewaste.com/denver-recycling"
_NEWS = "https://www.denverpost.com/2026/recycling-rules"
_PRIVATE = "https://intranet.example/recycling"
_SORTINGS = {
    _GOV: CandidateSorting(
        official=True, layer=SourceLayer.LOCAL, domain_class=DomainClass.GOV
    ),
    _HAULER: CandidateSorting(
        official=False,
        layer=SourceLayer.LOCAL,
        domain_class=DomainClass.HAULER,
    ),
    _NEWS: CandidateSorting(
        official=False, layer=SourceLayer.LOCAL, domain_class=DomainClass.NEWS
    ),
}


@final
class _Discovery:
    def __init__(
        self,
        hits: list[str],
        *,
        refusals: dict[str, FetchError] | None = None,
        fetcher: SourceFetcher | None = None,
    ) -> None:
        self.jurisdictions = MemJurisdictionRepo()
        colorado = make_jurisdiction(
            name="Colorado", slug="colorado-us", type=JurisdictionType.STATE
        )
        self.denver = make_jurisdiction(parent_id=colorado.id)
        self.jurisdictions.save(colorado)
        self.jurisdictions.save(self.denver)
        self.candidates = MemCandidateRepo()
        self.ingestion = MemIngestionRepo()
        self.search = FakeSourceSearch(
            [SearchHit(url=url, title=f"title of {url}") for url in hits]
        )
        self.fetcher = FakeSourceFetcher(
            b"Aluminum cans go in the purple cart.", refusals=refusals
        )
        self.sorter = FakeCandidateSorter(_SORTINGS)
        self.use_case = DiscoverSources(
            jurisdiction_repo=self.jurisdictions,
            candidate_repo=self.candidates,
            ingestion_repo=self.ingestion,
            tools=DiscoveryTools(
                search=self.search,
                fetcher=fetcher or self.fetcher,
                reader=PlainTextReader(title="Recycling | Denver"),
                sorter=self.sorter,
            ),
            clock=lambda: _AT,
        )


def test_discovery_lists_each_hit_sorted_and_weighted_for_the_place() -> None:
    discovery = _Discovery([_GOV])

    [candidate] = discovery.use_case.execute("denver-co-us")

    assert candidate.state is CandidateState.LISTED
    assert candidate.jurisdiction_id == discovery.denver.id
    assert candidate.url == _GOV
    assert candidate.title == "Recycling | Denver"
    assert candidate.sorting == _SORTINGS[_GOV]
    assert candidate.trust_weight == 3
    assert candidate.found_at == _AT
    assert discovery.candidates.find_candidates(discovery.denver.id) == [
        candidate
    ]


def test_the_search_and_the_sorter_name_the_place_with_its_parents() -> None:
    discovery = _Discovery([_GOV])

    _ = discovery.use_case.execute("denver-co-us")

    [query] = discovery.search.queries
    assert "City and County of Denver, Colorado" in query
    [request] = discovery.sorter.requests
    assert request.place == "City and County of Denver, Colorado"
    assert request.text == "Aluminum cans go in the purple cart."


def test_gov_ranks_above_the_hauler_and_the_hauler_above_news() -> None:
    discovery = _Discovery([_NEWS, _HAULER, _GOV])

    ranked = discovery.use_case.execute("denver-co-us")

    assert [c.url for c in ranked] == [_GOV, _HAULER, _NEWS]
    assert [c.trust_weight for c in ranked] == [3, 2, 1]


def test_discovery_extracts_nothing() -> None:
    discovery = _Discovery([_GOV, _HAULER])

    _ = discovery.use_case.execute("denver-co-us")

    assert discovery.ingestion.batches == {}
    assert discovery.ingestion.sources == {}


def test_a_refused_address_is_recorded_and_nothing_read_from_it_kept() -> None:
    refusal = FetchError("refused: 10.0.0.5 is a private address")
    discovery = _Discovery([_PRIVATE, _GOV], refusals={_PRIVATE: refusal})

    ranked = discovery.use_case.execute("denver-co-us")

    refused = ranked[-1]
    assert refused.url == _PRIVATE
    assert refused.state is CandidateState.REFUSED
    assert refused.refusal is not None
    assert "10.0.0.5" in refused.refusal
    assert refused.sorting is None
    assert refused.title == f"title of {_PRIVATE}"
    assert [r.url for r in discovery.sorter.requests] == [_GOV]


def test_the_real_fetcher_refuses_a_hit_resolving_to_the_metadata_ip() -> None:
    discovery = _Discovery([_PRIVATE, _GOV], fetcher=HttpSourceFetcher())

    def resolve(host: str) -> list[str]:
        if host == "intranet.example":
            return ["169.254.169.254"]
        return ["93.184.216.34"]

    with (
        patch(
            "src.infra.external.source_fetcher._resolve_all_ips",
            side_effect=resolve,
        ),
        patch(
            "src.infra.external.source_fetcher._http_get",
            return_value=(
                b"Aluminum cans go in the purple cart.",
                "text/plain",
            ),
        ) as http_get,
    ):
        ranked = discovery.use_case.execute("denver-co-us")

    refused = ranked[-1]
    assert refused.url == _PRIVATE
    assert refused.state is CandidateState.REFUSED
    assert refused.refusal is not None
    assert "169.254.169.254" in refused.refusal
    assert [call.args[0] for call in http_get.call_args_list] == [_GOV]
    assert [r.url for r in discovery.sorter.requests] == [_GOV]


def test_every_candidate_is_read_through_the_fetcher() -> None:
    discovery = _Discovery([_GOV, _NEWS])

    _ = discovery.use_case.execute("denver-co-us")

    assert discovery.fetcher.fetched == [_GOV, _NEWS]


def test_a_second_run_keeps_one_candidate_per_address() -> None:
    discovery = _Discovery([_GOV])
    [first] = discovery.use_case.execute("denver-co-us")

    [again] = discovery.use_case.execute("denver-co-us")

    assert again == first
    assert discovery.fetcher.fetched == [_GOV]


def test_a_registered_address_is_not_listed_again() -> None:
    discovery = _Discovery([_GOV, _NEWS])
    discovery.ingestion.save_registered_source(
        RegisteredSource(
            id=RegisteredSourceId(uuid.uuid4()),
            url=_GOV,
            jurisdiction_id=discovery.denver.id,
            layer=SourceLayer.LOCAL,
            region="Colorado",
        )
    )

    ranked = discovery.use_case.execute("denver-co-us")

    assert [c.url for c in ranked] == [_NEWS]


def test_an_address_that_is_not_http_is_never_fetched() -> None:
    discovery = _Discovery(["ftp://files.example/recycling.pdf", _GOV])

    ranked = discovery.use_case.execute("denver-co-us")

    assert [c.url for c in ranked] == [_GOV]
    assert discovery.fetcher.fetched == [_GOV]


def test_discovery_for_an_unknown_place_is_refused() -> None:
    discovery = _Discovery([_GOV])

    with pytest.raises(EntityNotFoundError):
        _ = discovery.use_case.execute("nowhere")

    assert discovery.search.queries == []
