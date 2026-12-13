"""HtmlSourceReader: fetched HTML read into text, one block per line."""

from pathlib import Path

import pytest

from src.domain.ingestion.source_fetcher import (
    SourceFetchResult,
    UnreadableSourceError,
)
from src.infra.external.source_reader import HtmlSourceReader

_FIXTURE = (
    Path(__file__).parent / "fixtures" / "denver-accepted-for-recycling.html"
)
_URL = (
    "https://www.denvergov.org/My-Property/Recycle-Compost-Trash/Recycle/"
    + "Accepted-for-Recycling"
)


def _read_fixture() -> list[str]:
    fetched = SourceFetchResult(
        url=_URL,
        body=_FIXTURE.read_bytes(),
        content_type="text/html; charset=utf-8",
    )
    return HtmlSourceReader().read(fetched).text.split("\n")


def test_the_tin_and_steel_line_reads_whole_on_its_own_line() -> None:
    lines = _read_fixture()

    assert (
        "Tin and steel cans, like soup, fruit, vegetable, and pet food cans"
        in lines
    )


def test_inline_markup_stays_on_its_line() -> None:
    assert "Aluminum foil (clean and balled up)" in _read_fixture()


def test_each_list_item_is_its_own_line() -> None:
    lines = _read_fixture()

    start = lines.index("Aluminum beverage cans")
    assert lines[start : start + 4] == [
        "Aluminum beverage cans",
        "Tin and steel cans, like soup, fruit, vegetable, and pet food cans",
        "Aluminum foil (clean and balled up)",
        "Aluminum catering and pie trays",
    ]


def test_a_section_note_reads_as_its_own_line() -> None:
    assert (
        "All items should be empty and free of food residue" in _read_fixture()
    )


def test_entities_decode_and_spaces_collapse() -> None:
    lines = _read_fixture()

    assert (
        "NO PLASTIC BAGS of any kind allowed in the recycling. If you bag"
        + " your recycling, empty out all items and throw the bag away."
    ) in lines
    assert (
        "2 inches or larger: if an item is smaller than the palm of your"
        + " hand, it’s too small to recycle."
    ) in lines


def test_scripts_styles_and_empty_lines_are_dropped() -> None:
    text = "\n".join(_read_fixture())

    assert "_recollect_config" not in text
    assert "dataLayer" not in text
    assert "font-weight" not in text
    assert "" not in _read_fixture()


def test_the_page_title_is_read() -> None:
    fetched = SourceFetchResult(
        url=_URL,
        body=_FIXTURE.read_bytes(),
        content_type="text/html",
    )

    reading = HtmlSourceReader().read(fetched)

    assert reading.title == "Accepted for Recycling - City and County of Denver"
    assert reading.text.split("\n")[0] == "Skip to main content"


def test_a_page_with_no_title_reads_with_none() -> None:
    fetched = SourceFetchResult(
        url=_URL, body=b"<p>Glass jars</p>", content_type="text/html"
    )

    reading = HtmlSourceReader().read(fetched)

    assert reading.title is None
    assert reading.text == "Glass jars"


def test_a_non_html_source_is_refused() -> None:
    fetched = SourceFetchResult(
        url="https://example.com/plan.pdf",
        body=b"%PDF-1.7",
        content_type="application/pdf",
    )

    with pytest.raises(UnreadableSourceError, match="application/pdf"):
        _ = HtmlSourceReader().read(fetched)
