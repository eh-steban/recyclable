"""Reading a PDF: only the registered pages, a line each (AC-90)."""

import zlib

import pytest

from src.domain.ingestion.source_fetcher import (
    SourceFetchResult,
    UnreadableSourceError,
)
from src.infra.external.pdf_text import missing_words
from src.infra.external.source_reader import (
    PdfSourceReader,
    SourceFormatReader,
)
from tests.utils.pdf import (
    COLUMN_X,
    Compressed,
    Joined,
    Open,
    Wide,
    grid_page,
    table_page,
    text_pdf,
)

_STATE_LIST = (
    "https://circularactionalliance.org/wp-content/uploads/2026/11/"
    + "CAA-Colorado-Amended-Program-Plan-FINAL-SUBMITTAL.pdf"
)


def _plan() -> SourceFetchResult:
    """A 107-page plan; pages 102-106 hold the state list's tables."""
    pages = [[f"Chapter text on page {n}."] for n in range(1, 108)]
    pages[101] = [
        "Table 21: Minimum Recyclables List and Collection Method",
        "Paper Newspaper, Newsprint Curbside",
    ]
    pages[105] = ["Table 23: Materials Not Collected"]
    return SourceFetchResult(
        url=_STATE_LIST, body=text_pdf(pages), content_type="application/pdf"
    )


def test_only_the_registered_pages_are_read() -> None:
    reading = SourceFormatReader().read(_plan(), pages="102-106")

    lines = reading.text.split("\n")
    assert lines[:2] == [
        "Table 21: Minimum Recyclables List and Collection Method",
        "Paper Newspaper, Newsprint Curbside",
    ]
    assert "Table 23: Materials Not Collected" in lines
    assert "Chapter text on page 104." in lines
    assert "Chapter text on page 101." not in reading.text
    assert "Chapter text on page 107." not in reading.text


def test_a_pdf_registered_without_pages_is_read_whole() -> None:
    reading = SourceFormatReader().read(_plan())

    assert "Chapter text on page 1." in reading.text
    assert "Chapter text on page 107." in reading.text


def test_pages_beyond_the_document_are_refused() -> None:
    with pytest.raises(UnreadableSourceError, match="107 pages"):
        _ = SourceFormatReader().read(_plan(), pages="106-110")


def test_a_body_that_is_not_a_pdf_is_refused() -> None:
    fetched = SourceFetchResult(
        url=_STATE_LIST, body=b"not a pdf", content_type="application/pdf"
    )

    with pytest.raises(UnreadableSourceError):
        _ = SourceFormatReader().read(fetched, pages="102-106")


def test_html_is_still_read_as_html() -> None:
    fetched = SourceFetchResult(
        url="https://example.gov/page",
        body=b"<html><body><p>Glass bottles</p></body></html>",
        content_type="text/html",
    )

    assert SourceFormatReader().read(fetched).text == "Glass bottles"


_HEADER = ("Material Class", "Covered Material Category", "Collection Method")


def _read_page(page: bytes) -> list[str]:
    fetched = SourceFetchResult(
        url=_STATE_LIST, body=text_pdf([page]), content_type="application/pdf"
    )
    return SourceFormatReader().read(fetched).text.split("\n")


def test_a_table_row_is_one_line_its_cells_split_by_tabs() -> None:
    page = table_page(
        ["Table 21: Minimum Recyclables List"],
        [
            _HEADER,
            (
                "Metal",
                "Steel Aerosol Containers\n(empty)",
                "Curbside or\nDrop-off",
            ),
        ],
        ["Text after the table."],
    )

    assert _read_page(page) == [
        "Table 21: Minimum Recyclables List",
        "Material Class\tCovered Material Category\tCollection Method",
        "Metal\tSteel Aerosol Containers (empty)\tCurbside or Drop-off",
        "Text after the table.",
    ]


def test_a_class_with_no_border_between_rows_is_read_in_each_row() -> None:
    page = table_page(
        [],
        [
            _HEADER,
            ("Other", "Antifreeze Containers", "Not Collected"),
            (Joined("Other"), "Motor Oil Containers", "Not Collected"),
        ],
    )

    assert _read_page(page)[1:] == [
        "Other\tAntifreeze Containers\tNot Collected",
        "Other\tMotor Oil Containers\tNot Collected",
    ]


def test_a_merged_cell_named_once_names_every_row_it_spans() -> None:
    page = table_page(
        [],
        [
            _HEADER,
            ("Metal", "Steel Containers", "Curbside"),
            (Joined(), "Aluminum Beverage Containers", "Curbside"),
        ],
    )

    assert _read_page(page)[2] == (
        "Metal\tAluminum Beverage Containers\tCurbside"
    )


def test_an_empty_cell_with_its_own_border_stays_empty() -> None:
    page = table_page(
        [],
        [
            _HEADER,
            ("Glass", "Clear or Colored Glass", "Curbside"),
            ("", "Ceramic", "Not Collected"),
        ],
    )

    assert _read_page(page)[2] == "\tCeramic\tNot Collected"


def test_a_merged_cell_named_in_a_lower_row_names_every_row_it_spans() -> None:
    page = table_page(
        [],
        [
            _HEADER,
            ("Glass", "Clear or Colored Glass", "Curbside"),
            ("", "Steel Containers", "Curbside"),
            (Joined("Metal"), "Aluminum Beverage Containers", "Curbside"),
        ],
    )

    assert _read_page(page)[2:] == [
        "Metal\tSteel Containers\tCurbside",
        "Metal\tAluminum Beverage Containers\tCurbside",
    ]


def test_a_pdf_is_titled_by_its_metadata_when_it_has_a_title() -> None:
    titled = SourceFetchResult(
        url=_STATE_LIST,
        body=text_pdf([["Text."]], title="Final Colorado Program Plan"),
        content_type="application/pdf",
    )
    untitled = SourceFetchResult(
        url=_STATE_LIST,
        body=text_pdf([["Text."]]),
        content_type="application/pdf",
    )

    assert SourceFormatReader().read(titled).title == (
        "Final Colorado Program Plan"
    )
    assert SourceFormatReader().read(untitled).title is None


def test_a_pdf_cut_short_is_refused() -> None:
    body = text_pdf([["Text."]] * 3)
    fetched = SourceFetchResult(
        url=_STATE_LIST,
        body=body[: len(body) // 2],
        content_type="application/pdf",
    )

    with pytest.raises(UnreadableSourceError):
        _ = SourceFormatReader().read(fetched)


def test_a_row_across_every_column_is_read_once_in_its_first_cell() -> None:
    page = table_page(
        [],
        [
            _HEADER,
            Wide("Section Two Plastics"),
            ("Plastic", "Bottles", "Curbside"),
        ],
    )

    assert _read_page(page)[1:] == [
        "Section Two Plastics\t\t",
        "Plastic\tBottles\tCurbside",
    ]


def test_a_word_across_a_row_border_is_read_in_the_row_holding_its_middle() -> (
    None
):
    # The second row's top border is at y = 730; the word sits mostly
    # below it, in the second row.
    page = table_page(
        [],
        [("A", "B", "C"), ("", "Y", "Z")],
        loose=[(44, 724, "Straddle")],
    )

    assert _read_page(page) == ["A\tB\tC", "Straddle\tY\tZ"]


def test_a_table_drawn_past_the_page_edge_is_still_read() -> None:
    page = table_page(
        [],
        [_HEADER, ("Metal", "Steel Containers", "Curbside")],
        column_x=(*COLUMN_X[:-1], 700),
    )

    assert _read_page(page)[1] == "Metal\tSteel Containers\tCurbside"


def test_text_wrapped_once_in_a_merged_cell_names_every_row_whole() -> None:
    page = table_page(
        [],
        [
            _HEADER,
            ("Metal", "Steel Containers", "Curbside or"),
            (Joined("Metal"), "Aluminum Containers", Joined("Drop-off")),
        ],
    )

    assert _read_page(page)[1:] == [
        "Metal\tSteel Containers\tCurbside or Drop-off",
        "Metal\tAluminum Containers\tCurbside or Drop-off",
    ]


def test_a_cell_with_no_box_of_its_own_is_read_within_its_column() -> None:
    page = table_page(
        [],
        [
            _HEADER,
            ("Glass", "Ceramic", "Not Collected"),
            (Open("Other"), "Antifreeze Containers", "Not Collected"),
        ],
    )

    assert _read_page(page)[2] == (
        "Other\tAntifreeze Containers\tNot Collected"
    )


def test_text_beside_a_table_row_is_read_as_its_own_line() -> None:
    page = table_page(
        [],
        [_HEADER, ("Metal", "Steel Containers", "Curbside")],
        loose=[(564, 717, "Note")],
    )

    lines = _read_page(page)

    assert "Metal\tSteel Containers\tCurbside" in lines
    assert "Note" in lines


def test_a_pdf_that_unpacks_past_the_memory_cap_is_refused() -> None:
    bomb = Compressed(zlib.compress(b" " * 400_000_000))
    fetched = SourceFetchResult(
        url=_STATE_LIST, body=text_pdf([bomb]), content_type="application/pdf"
    )

    with pytest.raises(UnreadableSourceError, match="too large"):
        _ = PdfSourceReader(memory_cap_bytes=256 * 2**20).read(fetched)


def test_a_pdf_that_reads_past_the_time_limit_is_refused() -> None:
    fetched = SourceFetchResult(
        url=_STATE_LIST,
        body=text_pdf([grid_page(120)]),
        content_type="application/pdf",
    )

    with pytest.raises(UnreadableSourceError, match="took longer"):
        _ = PdfSourceReader(time_limit_s=1.0).read(fetched)


def test_a_word_on_the_page_but_in_no_line_read_is_missing() -> None:
    page = ["Metal", "Steel", "Containers", "Curbside", "Note", "Note"]

    assert missing_words(page, ["Metal\tSteel Containers\tCurbside Note"]) == [
        "Note"
    ]
    assert (
        missing_words(page, ["Metal Steel Containers Curbside Note Note"]) == []
    )
