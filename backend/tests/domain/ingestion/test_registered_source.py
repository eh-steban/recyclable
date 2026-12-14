"""RegisteredSource: what the owner registers before a run reads it."""

import uuid

import pytest

from src.domain.ingestion.registered_source import (
    RegisteredSource,
    RegisteredSourceId,
    SourceLayer,
    page_numbers,
)
from src.domain.knowledge_base.jurisdiction import JurisdictionId

_DENVER_PAGE = (
    "https://www.denvergov.org/My-Property/Recycle-Compost-Trash/Recycle/"
    + "Accepted-for-Recycling"
)


def _source(
    *,
    url: str = _DENVER_PAGE,
    region: str = "Colorado",
    pages: str | None = None,
) -> RegisteredSource:
    return RegisteredSource(
        id=RegisteredSourceId(uuid.uuid4()),
        url=url,
        jurisdiction_id=JurisdictionId(uuid.uuid4()),
        layer=SourceLayer.LOCAL,
        region=region,
        pages=pages,
    )


def test_a_registered_source_keeps_its_address_place_layer_and_region() -> None:
    source = _source(region="Colorado")

    assert source.url == _DENVER_PAGE
    assert source.layer is SourceLayer.LOCAL
    assert source.region == "Colorado"
    assert source.pages is None


@pytest.mark.parametrize("url", ["", "ftp://example.com/x", "denvergov.org"])
def test_an_address_that_is_not_http_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match="url"):
        _ = _source(url=url)


def test_a_blank_region_is_refused() -> None:
    with pytest.raises(ValueError, match="region"):
        _ = _source(region="  ")


@pytest.mark.parametrize("pages", ["102-106", "12", "7-7"])
def test_a_page_range_is_accepted(pages: str) -> None:
    assert _source(pages=pages).pages == pages


@pytest.mark.parametrize("pages", ["", "a-b", "106-102", "0-3", "1,2"])
def test_a_malformed_page_range_is_refused(pages: str) -> None:
    with pytest.raises(ValueError, match="pages"):
        _ = _source(pages=pages)


@pytest.mark.parametrize(
    ("pages", "numbers"), [("102-106", [102, 103, 104, 105, 106]), ("7", [7])]
)
def test_a_page_range_names_its_pages(pages: str, numbers: list[int]) -> None:
    assert list(page_numbers(pages)) == numbers
