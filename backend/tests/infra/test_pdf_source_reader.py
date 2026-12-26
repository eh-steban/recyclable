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
    placed_page,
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


# -- a page set in columns ---------------------------------------------------


def _column(x: float, *lines: str) -> list[tuple[float, float, str]]:
    return [(x, 700 - 12 * i, line) for i, line in enumerate(lines)]


def _lines(*texts: list[tuple[float, float, str]]) -> list[str]:
    page = placed_page([text for column in texts for text in column])
    return _read_page(page)


def test_columns_are_read_one_after_another() -> None:
    lines = _lines(
        [(40, 730, "What we take at the center")],
        _column(40, "PAPER", "* newspaper with inserts", "* junk mail"),
        _column(240, "GLASS", "* glass bottles and jars", "* no ceramics"),
    )

    assert lines == [
        "What we take at the center",
        "PAPER",
        "* newspaper with inserts",
        "* junk mail",
        "GLASS",
        "* glass bottles and jars",
        "* no ceramics",
    ]


def test_an_item_wrapped_in_its_column_is_one_line() -> None:
    lines = _lines(
        [
            (40, 700, "* paperboard, such as cereal"),
            (48, 688, "boxes and shoe boxes"),
            (40, 676, "* magazines"),
        ],
        _column(240, "* glass bottles", "* glass jars", "* no mirrors"),
    )

    assert lines[:2] == [
        "* paperboard, such as cereal boxes and shoe boxes",
        "* magazines",
    ]


def test_a_table_without_borders_keeps_each_answer_with_its_item() -> None:
    lines = _lines(
        _column(40, "Glass bottles and jars", "Window glass", "Tin cans"),
        _column(240, "Yes", "No", "Yes"),
    )

    assert lines == [
        "Glass bottles and jars Yes",
        "Window glass No",
        "Tin cans Yes",
    ]


def _two_short_lists() -> bytes:
    return placed_page(
        [
            *_column(40, "Bagged recyclables", "Clothing", "Foam cups"),
            *_column(240, "Diapers", "Dryer lint", "Pet waste"),
        ]
    )


def _read_marked(page: bytes) -> list[str]:
    fetched = SourceFetchResult(
        url=_STATE_LIST, body=text_pdf([page]), content_type="application/pdf"
    )
    reading = SourceFormatReader().read(fetched, in_columns=True)
    return reading.text.split("\n")


def test_a_page_marked_as_set_in_columns_keeps_level_lists_apart() -> None:
    assert _read_marked(_two_short_lists()) == [
        "Bagged recyclables",
        "Clothing",
        "Foam cups",
        "Diapers",
        "Dryer lint",
        "Pet waste",
    ]


def test_level_lists_are_read_as_rows_when_the_page_is_not_marked() -> None:
    assert _read_page(_two_short_lists()) == [
        "Bagged recyclables Diapers",
        "Clothing Dryer lint",
        "Foam cups Pet waste",
    ]


def test_lists_well_below_a_heading_are_kept_apart_on_a_marked_page() -> None:
    page = placed_page(
        [
            (40, 760, "Leave these out of the cart"),
            (40, 580, "Bagged recyclables"),
            (40, 568, "Clothing"),
            (40, 556, "Foam cups"),
            (240, 580, "Diapers"),
            (240, 568, "Dryer lint"),
            (240, 556, "Pet waste"),
        ]
    )

    assert _read_marked(page) == [
        "Leave these out of the cart",
        "Bagged recyclables",
        "Clothing",
        "Foam cups",
        "Diapers",
        "Dryer lint",
        "Pet waste",
    ]


def test_a_ruled_table_keeps_its_rows_on_a_marked_page() -> None:
    items = ("Cans", "Foil", "Pans", "Lids")
    page = table_page(
        ["Minimum Recyclables List"],
        [_HEADER, *(("Metal", item, "Curbside") for item in items)],
    )

    assert _read_marked(page)[2:] == [
        f"Metal\t{item}\tCurbside" for item in items
    ]


def test_a_table_without_borders_beside_columns_keeps_its_rows() -> None:
    lines = _lines(
        _column(40, "* newspaper and junk mail", "* cardboard", "* books"),
        _column(240, "* glass bottles and jars", "* no mirrors", "* no cups"),
        [(40, 500, "Glass bottles and jars"), (240, 500, "Yes")],
        [(40, 488, "Window glass from a house"), (240, 488, "No")],
        [(40, 476, "Tin cans of any size"), (240, 476, "Yes")],
    )

    assert "Window glass from a house No" in lines


def test_a_plain_lists_items_are_not_joined() -> None:
    lines = _lines(
        _column(40, "* paper", "* cardboard", "* cartons", "* books"),
        _column(
            240, "Rinsed bottles, jars and jugs", "No plastic bags", "Tin cans"
        ),
        [(240, 640, "Foil and pie plates")],
    )

    assert "Rinsed bottles, jars and jugs" in lines
    assert "No plastic bags" in lines


def test_long_answers_stay_with_their_items() -> None:
    lines = _lines(
        _column(
            40,
            "Empty aerosol cans of any kind",
            "Plastic bags and shrink wrap",
            "Paint cans with dried paint",
        ),
        _column(
            320,
            "Put it in your blue cart",
            "Take it back to the store",
            "Bring it to the paint shop",
        ),
    )

    assert "Plastic bags and shrink wrap Take it back to the store" in lines


def test_an_answer_centred_beside_a_wrapped_item_stays_by_it() -> None:
    lines = _lines(
        [(40, 700, "Glass bottles and jars of any"), (40, 688, "color")],
        [(40, 670, "Window glass, mirrors and"), (40, 658, "dishes")],
        [(40, 640, "Tin and steel cans, labels"), (40, 628, "left on")],
        [(320, 694, "Yes"), (320, 664, "No"), (320, 634, "Yes")],
    )

    text = " ".join(lines)
    assert text.index("Yes") < text.index("Window glass")
    assert text.index("No") < text.index("Tin and steel")


def test_a_gap_level_across_two_columns_does_not_end_them() -> None:
    lines = _lines(
        _column(40, "ACCEPTED", "* paper", "* books"),
        [(40, 630, "* glass jars"), (40, 618, "* tin cans")],
        [(40, 606, "* jugs")],
        _column(320, "NOT ACCEPTED", "* foam", "* film"),
        [(320, 630, "* diapers"), (320, 618, "* hoses"), (320, 606, "* rope")],
    )

    assert lines.index("* jugs") < lines.index("NOT ACCEPTED")


def test_lists_that_wrap_in_columns_are_each_read_whole() -> None:
    lines = _lines(
        _column(40, "Soup, Stew, Rice,", "Pasta, Beans &", "Stale Crackers"),
        _column(240, "Paper Napkins, Tea", "Filters, Flour Sacks,", "Twigs"),
    )

    assert lines == [
        "Soup, Stew, Rice, Pasta, Beans & Stale Crackers",
        "Paper Napkins, Tea Filters, Flour Sacks, Twigs",
    ]


def test_an_answer_stays_by_an_item_that_wraps_at_a_comma() -> None:
    lines = _lines(
        _column(40, "Glass bottles,", "Window glass", "Tin cans"),
        _column(240, "Yes", "No", "Yes"),
    )

    assert "Window glass No" in lines


def test_a_line_under_a_wrapped_list_stays_its_own() -> None:
    lines = _lines(
        _column(40, "Soup, Stew,", "Rice, Beans", "Fish", "No Plastic Bags"),
        _column(240, "Napkins, Bags,", "Filters, Tea", "Twigs", "No Foil"),
    )

    assert "No Plastic Bags" in lines
    assert "No Foil" in lines


def test_large_words_beside_a_list_are_read_before_it() -> None:
    page = placed_page(
        _column(140, "Diapers", "Dryer lint", "Pet waste", "Toys", "Hoses"),
        large=[(40, 676, "NO!")],
    )

    assert _read_page(page)[:2] == ["NO!", "Diapers"]


def test_bulleted_items_that_hold_commas_stay_apart() -> None:
    lines = _lines(
        _column(
            40,
            "* Bottles, jugs, tubs &",
            "lids, caps",
            "* Cans, foil, trays",
            "* Boxes, bags",
        ),
        _column(240, "* Foam, film,", "wrap, bags", "* Diapers", "* Hoses"),
    )

    assert "* Cans, foil, trays" in lines
    assert "* Boxes, bags" in lines


def test_answers_stay_by_their_items_when_cells_on_both_sides_wrap() -> None:
    lines = _lines(
        _column(40, "Bottles, jars,", "jugs", "Window glass", "Tin cans"),
        _column(240, "Yes, rinsed,", "no lids", "No", "Yes"),
    )

    assert "Window glass No" in lines
    assert "Tin cans Yes" in lines
