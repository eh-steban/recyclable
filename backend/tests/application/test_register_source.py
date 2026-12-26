"""RegisterSource: registration upserts on the address (INV-OPS-002)."""

import pytest

from src.application.register_source import (
    RegisterSource,
    RegisterSourceCommand,
)
from src.domain.exceptions import (
    EntityNotFoundError,
    SourceDocumentPlaceConflictError,
)
from src.domain.ingestion.registered_source import SourceLayer
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_source_document,
)
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.source_repo import MemSourceRepo

_PAGE = (
    "https://www.denvergov.org/My-Property/Recycle-Compost-Trash/Recycle/"
    + "Accepted-for-Recycling"
)
_FAQ = (
    "https://www.denvergov.org/My-Property/Recycle-Compost-Trash/Recycle/"
    + "Recycling-Service"
)


def _command(
    url: str = _PAGE, region: str = "Colorado", pages: str | None = None
) -> RegisterSourceCommand:
    return RegisterSourceCommand(
        url=url,
        place_slug="denver-co-us",
        layer=SourceLayer.LOCAL,
        region=region,
        pages=pages,
    )


def _use_case(
    mem_jurisdiction_repo: MemJurisdictionRepo,
    repo: MemIngestionRepo,
    sources: MemSourceRepo | None = None,
) -> RegisterSource:
    mem_jurisdiction_repo.save(make_jurisdiction(slug="denver-co-us"))
    return RegisterSource(
        jurisdiction_repo=mem_jurisdiction_repo,
        ingestion_repo=repo,
        source_repo=sources or MemSourceRepo(),
    )


def test_registering_records_the_address_place_layer_and_region(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    repo = MemIngestionRepo()
    use_case = _use_case(mem_jurisdiction_repo, repo)

    source = use_case.execute(_command())

    denver = mem_jurisdiction_repo.find_by_slug("denver-co-us")
    assert denver is not None
    assert repo.find_registered_source_by_url(_PAGE) == source
    assert source.jurisdiction_id == denver.id
    assert source.layer is SourceLayer.LOCAL
    assert source.region == "Colorado"


def test_registering_the_same_address_twice_keeps_one_source(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    repo = MemIngestionRepo()
    use_case = _use_case(mem_jurisdiction_repo, repo)

    first = use_case.execute(_command())
    second = use_case.execute(_command(region="Colorado, US"))

    assert list(repo.sources) == [_PAGE]
    assert second.id == first.id
    assert second.region == "Colorado, US"


def test_a_different_address_is_a_new_source_and_the_first_keeps_its_own(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    repo = MemIngestionRepo()
    use_case = _use_case(mem_jurisdiction_repo, repo)

    first = use_case.execute(_command(url=_PAGE))
    second = use_case.execute(_command(url=_FAQ))

    assert second.id != first.id
    kept = repo.find_registered_source_by_url(_PAGE)
    assert kept is not None
    assert kept.id == first.id
    assert kept.url == _PAGE


def test_an_unknown_place_is_refused(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    repo = MemIngestionRepo()
    use_case = RegisterSource(
        jurisdiction_repo=mem_jurisdiction_repo,
        ingestion_repo=repo,
        source_repo=MemSourceRepo(),
    )

    with pytest.raises(EntityNotFoundError, match="denver-co-us"):
        _ = use_case.execute(_command())
    assert repo.sources == {}


def test_an_address_whose_document_is_under_another_place_is_refused(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    repo = MemIngestionRepo()
    sources = MemSourceRepo()
    elsewhere = make_jurisdiction(name="Boulder", slug="boulder-co-us")
    mem_jurisdiction_repo.save(elsewhere)
    sources.save(make_source_document(jurisdiction_id=elsewhere.id, url=_PAGE))
    use_case = _use_case(mem_jurisdiction_repo, repo, sources)

    with pytest.raises(SourceDocumentPlaceConflictError, match="Boulder"):
        _ = use_case.execute(_command())
    assert repo.sources == {}


def test_an_address_whose_document_is_under_the_same_place_registers(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    repo = MemIngestionRepo()
    sources = MemSourceRepo()
    use_case = _use_case(mem_jurisdiction_repo, repo, sources)
    denver = mem_jurisdiction_repo.find_by_slug("denver-co-us")
    assert denver is not None
    sources.save(make_source_document(jurisdiction_id=denver.id, url=_PAGE))

    source = use_case.execute(_command())

    assert repo.find_registered_source_by_url(_PAGE) == source
