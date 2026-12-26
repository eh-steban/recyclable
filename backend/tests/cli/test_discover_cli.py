"""`python -m src.cli discover --place <slug>`: candidates committed and
printed ranked, nothing extracted (AC-97, AC-98, AC-99, AC-101)."""

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

import src.cli.discover as discover_cli
from src.application.discover_sources import DiscoveryTools
from src.config import settings
from src.domain.ingestion.discovery import (
    CandidateSorting,
    DomainClass,
    SearchError,
    SearchHit,
)
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.ingestion.source_fetcher import FetchError
from src.domain.knowledge_base.jurisdiction import JurisdictionType
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.external.source_fetcher import HttpSourceFetcher
from tests.utils.builders.knowledge_base import make_jurisdiction
from tests.utils.fakes.discovery import FakeCandidateSorter, FakeSourceSearch
from tests.utils.fakes.source_fetcher import FakeSourceFetcher, PlainTextReader

_GOV = "https://www.denvergov.org/recycle"
_NEWS = "https://www.denverpost.com/recycling"
_PRIVATE = "https://intranet.example/recycling"


class _FailingSearch:
    def search(self, query: str) -> list[SearchHit]:
        raise SearchError(f"HTTP 401 for {query!r}")


def _tools(search: FakeSourceSearch | _FailingSearch) -> DiscoveryTools:
    return DiscoveryTools(
        search=search,
        fetcher=FakeSourceFetcher(
            b"Cans go in the purple cart.",
            refusals={_PRIVATE: FetchError("refused: 10.0.0.5 is private")},
        ),
        reader=PlainTextReader(),
        sorter=FakeCandidateSorter(
            {
                _GOV: CandidateSorting(
                    official=True,
                    layer=SourceLayer.LOCAL,
                    domain_class=DomainClass.GOV,
                ),
                _NEWS: CandidateSorting(
                    official=False,
                    layer=SourceLayer.LOCAL,
                    domain_class=DomainClass.NEWS,
                ),
            }
        ),
    )


def test_the_cli_reads_candidates_through_the_target_restricted_fetcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wired: list[DiscoveryTools] = []

    def _capture(
        place_slug: str, engine: Engine, *, tools: DiscoveryTools
    ) -> str:
        _ = place_slug, engine
        wired.append(tools)
        return ""

    monkeypatch.setattr(settings, "exa_api_key", "exa-key")
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-key")
    monkeypatch.setattr(discover_cli, "get_engine", lambda: None)
    monkeypatch.setattr(discover_cli, "discover_and_report", _capture)

    discover_cli.main(["--place", "denver-co-us"])

    [tools] = wired
    assert isinstance(tools.fetcher, HttpSourceFetcher)


@pytest.fixture()
def denver_db(db_engine: Engine, clean_db: None) -> Engine:
    _ = clean_db
    colorado = make_jurisdiction(
        name="Colorado", slug="colorado-us", type=JurisdictionType.STATE
    )
    with Session(db_engine) as session, session.begin():
        repo = PgJurisdictionRepo(session)
        repo.save(colorado)
        repo.save(make_jurisdiction(parent_id=colorado.id))
    return db_engine


def _count(engine: Engine, table: str) -> int:
    with engine.connect() as conn:
        return int(
            conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
        )


@pytest.mark.integration
def test_discover_commits_the_candidates_and_prints_them_ranked(
    denver_db: Engine,
) -> None:
    search = FakeSourceSearch(
        [SearchHit(url=u, title=None) for u in (_PRIVATE, _NEWS, _GOV)]
    )

    report = discover_cli.discover_and_report(
        "denver-co-us", denver_db, tools=_tools(search)
    )

    assert _count(denver_db, "discovery_candidates") == 3
    assert _count(denver_db, "ingestion_batches") == 0
    assert _count(denver_db, "registered_sources") == 0
    lines = report.splitlines()
    gov = next(i for i, line in enumerate(lines) if _GOV in line)
    news = next(i for i, line in enumerate(lines) if _NEWS in line)
    refused = next(i for i, line in enumerate(lines) if _PRIVATE in line)
    assert gov < news < refused
    assert "official" in lines[gov + 1]
    assert "local layer" in lines[gov + 1]
    assert "trust weight 3" in lines[gov + 1]
    assert "10.0.0.5" in lines[refused + 1]


@pytest.mark.integration
def test_discover_for_an_unknown_place_exits_1(
    denver_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exited:
        _ = discover_cli.discover_and_report(
            "nowhere", denver_db, tools=_tools(FakeSourceSearch([]))
        )

    assert exited.value.code == 1
    assert "nowhere" in capsys.readouterr().err


@pytest.mark.integration
def test_a_failed_search_exits_1_and_commits_nothing(
    denver_db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exited:
        _ = discover_cli.discover_and_report(
            "denver-co-us", denver_db, tools=_tools(_FailingSearch())
        )

    assert exited.value.code == 1
    assert "401" in capsys.readouterr().err
    assert _count(denver_db, "discovery_candidates") == 0
