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


def _read(body: bytes, content_type: str = "text/html") -> str:
    page = SourceFetchResult(
        url="https://example.gov", content_type=content_type, body=body
    )
    return HtmlSourceReader().read(page).text


def test_characters_no_reader_sees_are_dropped() -> None:
    markup = "<p>Car\u200b batteries &#x202E;are\u00ad taken</p>"

    assert _read(markup.encode()) == "Car batteries are taken"


def test_a_charset_that_cannot_decode_falls_back_to_utf_8() -> None:
    assert _read(b"<p>Cans</p>", "text/html; charset=undefined") == "Cans"


@pytest.mark.parametrize(
    "hiding",
    ["hidden", "style='color:red; Display : none'", "style=visibility:hidden"],
)
def test_text_a_visitor_never_sees_is_not_read(
    hiding: str, caplog: pytest.LogCaptureFixture
) -> None:
    markup = (
        f"<div>Cans</div><div {hiding}><div>Batteries</div> are taken</div>"
        + f"<p {hiding}>Paint<p>Jars<br {hiding}> too"
    )

    assert _read(markup.encode()) == "Cans\nJars\ntoo"
    assert "Batteries" in caplog.text


@pytest.mark.parametrize(
    ("markup", "read"),
    [
        ("<ul><li hidden>x<li>Glass</ul><p>Tin</p>", "Glass\nTin"),
        ("<table><tr hidden><td>x<tr><td>Glass</table>Tin", "Glass\nTin"),
        ("<table><tr><td hidden>x<td>Glass</table>", "Glass"),
        ("<dl><dt hidden>x<dd>Glass</dl>", "Glass"),
        ("<div><p hidden>x</div>Glass", "Glass"),
        ("<p><span hidden>x</p>Glass", "Glass"),
        ("<div hidden><ul><li>x</li></ul>y</div>Glass", "Glass"),
        ("<div hidden/>x</div>Glass", "Glass"),
        ("<div hidden><b><p>x</b>y</p>z</div>Glass", "Glass"),
        ("<p hidden>x<br>y</p>Glass", "Glass"),
        ("<p>Tin <span hidden>x<br>y</span></p>Glass", "Tin\nGlass"),
        ("<table><thead hidden><tr><td>x<tbody><tr><td>Tin</table>", "Tin"),
        ("<dialog>x</dialog>Glass", "Glass"),
        ("<p style='display:/**/none'>x</p>Glass", "Glass"),
        ("<p style='opacity:0'>x</p>Glass", "Glass"),
        ("<p style='display:none;display:block'>Glass</p>", "Glass"),
        ("<p style='backface-visibility:hidden'>Glass</p>", "Glass"),
        ("<p hidden=until-found>Glass</p>", "Glass"),
    ],
)
def test_only_what_an_element_hides_is_left_out(markup: str, read: str) -> None:
    assert _read(markup.encode()) == read


def test_a_page_nested_past_reason_is_refused() -> None:
    with pytest.raises(UnreadableSourceError, match="nested"):
        _ = _read(b"<div>" * 100_000)
