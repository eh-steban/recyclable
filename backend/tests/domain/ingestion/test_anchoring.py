"""Anchoring finds the source passage a model's stated support rewords."""

import pytest

from src.domain.ingestion.anchoring import (
    ANCHOR_MIN_RATIO,
    MAX_WINDOW_CHARS,
    Passage,
    SourcePassages,
)

_METALS = (
    "Metals. Accepted: Aluminum beverage cans; Tin and steel cans, like"
    + " soup, fruit, vegetable, and pet food cans; Aluminum foil (clean and"
    + " balled up). All items should be empty and free of food residue."
)
_PAGE = "\n".join(
    [
        "NO PLASTIC BAGS of any kind allowed in the recycling.",
        "Glass. Accepted: Beverage bottles; Glass jars.",
        _METALS,
        "Paper. Accepted: greeting cards, postcards, letters, envelopes.",
        "When in doubt, throw it out!",
    ]
)


def test_a_reworded_support_anchors_to_the_line_it_rewords() -> None:
    found = SourcePassages(_PAGE).anchor(
        "tin and steel cans like soup, fruit, vegetable and pet food cans"
    )

    assert found is not None
    assert found.text == (
        "Tin and steel cans, like soup, fruit, vegetable, and pet food cans"
    )


def test_the_quote_is_the_source_span_as_read_not_normalized() -> None:
    page = "Plastics.\nClear “clam-shell” containers; Plastic cups"

    found = SourcePassages(page).anchor('clear "clam-shell" containers')

    assert found is not None
    assert found.text == "Clear “clam-shell” containers"
    assert page[found.start : found.end] == found.text


def test_an_invented_support_anchors_to_nothing() -> None:
    passages = SourcePassages(_PAGE)

    assert passages.anchor("Lithium batteries go in the blue cart.") is None
    best = passages.best("Lithium batteries go in the blue cart.")
    assert best is not None
    assert best.ratio < ANCHOR_MIN_RATIO


def test_a_note_anchors_to_the_notes_own_passage() -> None:
    found = SourcePassages(_PAGE).anchor(
        "all items should be empty and free of food residue"
    )

    assert found is not None
    assert found.text == "All items should be empty and free of food residue."


def test_a_parenthetical_step_anchors_to_its_own_words() -> None:
    found = SourcePassages(_PAGE).anchor("clean and balled up")

    assert found is not None
    assert found.text == "clean and balled up"


def test_an_item_of_a_comma_list_anchors_to_that_item() -> None:
    found = SourcePassages(_PAGE).anchor("postcards")

    assert found is not None
    assert found.text == "postcards"


def test_a_table_row_split_over_lines_anchors_to_the_run_of_lines() -> None:
    page = "\n".join(
        [
            "Table 21: Minimum Recyclables List",
            "Aseptic and gable-top cartons",
            "for food and beverage",
            "Curbside collection",
            "Plastic film",
        ]
    )

    found = SourcePassages(page).anchor(
        "Aseptic and gable-top cartons for food and beverage"
    )

    assert found is not None
    assert found.text == "Aseptic and gable-top cartons\nfor food and beverage"


def test_the_window_holds_the_passages_line_and_its_neighbours_only() -> None:
    passages = SourcePassages(_PAGE)
    found = passages.anchor("Aluminum beverage cans")
    assert found is not None

    window = passages.window(found)

    assert window == "\n".join(
        [
            "Glass. Accepted: Beverage bottles; Glass jars.",
            _METALS,
            "Paper. Accepted: greeting cards, postcards, letters, envelopes.",
        ]
    )
    assert "NO PLASTIC BAGS" not in window
    assert "When in doubt" not in window


def test_a_window_on_an_overlong_line_keeps_to_the_neighbouring_passages() -> (
    None
):
    filler = "; ".join(f"Item number {n}" for n in range(400))
    page = f"Accepted: {filler}; Steel cans; {filler}."
    passages = SourcePassages(page)
    found = passages.anchor("Steel cans")
    assert found is not None

    window = passages.window(found)

    assert window == "Item number 399; Steel cans; Item number 0"


def test_a_window_on_a_page_without_sentence_breaks_is_cut_around_it() -> None:
    filler = ", ".join(f"item number {n}" for n in range(400))
    page = f"{filler}, steel cans, {filler}"
    passages = SourcePassages(page)
    found = passages.anchor("steel cans")
    assert found is not None
    assert found.text == "steel cans"

    window = passages.window(found)

    assert len(window) == MAX_WINDOW_CHARS
    assert "steel cans" in window
    assert window in page


def test_a_passage_longer_than_a_window_anchors_nothing() -> None:
    page = " | ".join(f"item number {n}" for n in range(400))
    assert len(page) > MAX_WINDOW_CHARS

    assert SourcePassages(page).anchor(page.replace(" | ", " ")) is None


_TABLES = "\n".join(
    [
        "Table 21: Minimum Recyclables List and Collection Method",
        "Paper Newspaper, Newsprint Curbside",
        "Paper Corrugated Cardboard Curbside",
        "Aluminum Aluminum Beverage Cans Curbside",
        "Table 23: Covered Materials on Neither the MRL nor AML",
        "Other Textile Packaging (e.g., cloth bags) Not collected",
    ]
)


def test_a_table_row_is_given_the_title_of_the_table_it_sits_in() -> None:
    passages = SourcePassages(_TABLES)
    row = passages.anchor("Aluminum Aluminum Beverage Cans Curbside")
    later = passages.anchor("Other Textile Packaging (e.g., cloth bags)")
    assert row is not None
    assert later is not None

    assert passages.table_title(row) == (
        "Table 21: Minimum Recyclables List and Collection Method"
    )
    assert passages.table_title(later) == (
        "Table 23: Covered Materials on Neither the MRL nor AML"
    )


def test_a_passage_outside_any_table_has_no_table_title() -> None:
    passages = SourcePassages(_PAGE)
    found = passages.anchor("Aluminum beverage cans")
    assert found is not None

    assert passages.table_title(found) is None


_ROWS = "\n".join(
    [
        "Table 21: Minimum Recyclables List and Collection Method",
        "Material Class\tCovered Material Category\tCollection Method",
        "Metal\tSteel Containers\tCurbside",
        "Page 103",
        "Metal\tAluminum Beverage Containers\tCurbside",
        "Table 22: Additional Materials List and Solid Waste Collection",
        "Methods Based on Collection",
        "Material Class\tCovered Material Category\tCollection Method Based"
        + " on Collection",
        "Paper\tPaper Cups, Coated and Uncoated\tCurbside, Drop off, or"
        + " Other Means",
    ]
)


def test_a_table_row_reads_as_its_cells_named_by_their_headings() -> None:
    passages = SourcePassages(_ROWS)
    row = passages.anchor("Steel Containers Curbside")
    assert row is not None

    assert passages.table_row(row) == (
        "Table 21: Minimum Recyclables List and Collection Method."
        + " Material Class is Metal; Covered Material Category is Steel"
        + " Containers; Collection Method is Curbside."
    )


def test_a_row_after_a_page_break_keeps_its_tables_headings() -> None:
    passages = SourcePassages(_ROWS)
    row = passages.anchor("Aluminum Beverage Containers Curbside")
    assert row is not None

    assert passages.table_row(row) == (
        "Table 21: Minimum Recyclables List and Collection Method."
        + " Material Class is Metal; Covered Material Category is Aluminum"
        + " Beverage Containers; Collection Method is Curbside."
    )


def test_a_title_over_two_lines_is_read_whole() -> None:
    passages = SourcePassages(_ROWS)
    row = passages.anchor("Paper Cups, Coated and Uncoated")
    assert row is not None

    assert passages.table_row(row) == (
        "Table 22: Additional Materials List and Solid Waste Collection"
        + " Methods Based on Collection. Material Class is Paper; Covered"
        + " Material Category is Paper Cups, Coated and Uncoated; Collection"
        + " Method Based on Collection is Curbside, Drop off, or Other Means."
    )


def test_a_header_or_a_line_without_cells_is_no_table_row() -> None:
    passages = SourcePassages(_ROWS)
    header = passages.anchor("Material Class Covered Material Category")
    footer = passages.anchor("Page 103")
    assert header is not None
    assert footer is not None

    assert passages.table_row(header) is None
    assert passages.table_row(footer) is None


def test_an_empty_cell_is_left_out_of_the_row() -> None:
    passages = SourcePassages(
        "Table 23: Covered Materials on Neither the MRL nor AML\n"
        + "Material Class\tCovered Material Category\tCollection Method\n"
        + "\tCeramic\tNot Collected"
    )
    row = passages.anchor("Ceramic Not Collected")
    assert row is not None

    assert passages.table_row(row) == (
        "Table 23: Covered Materials on Neither the MRL nor AML."
        + " Covered Material Category is Ceramic; Collection Method is Not"
        + " Collected."
    )


def test_a_row_short_of_its_headers_cells_is_no_table_row() -> None:
    passages = SourcePassages(
        "Table 21: Minimum Recyclables List\n"
        + "Material Class\tCovered Material Category\tCollection Method\n"
        + "Metal\tSteel Containers"
    )
    row = passages.anchor("Metal Steel Containers")
    assert row is not None

    assert passages.table_row(row) is None


def test_cells_under_no_table_title_are_no_table_row() -> None:
    passages = SourcePassages("Class\tCategory\nMetal\tSteel Containers")
    row = passages.anchor("Metal Steel Containers")
    assert row is not None

    assert passages.table_row(row) is None


def test_cells_far_below_a_table_title_are_no_row_of_that_table() -> None:
    passages = SourcePassages(
        "\n".join(
            [
                "Table 9: Collection Volumes by Year",
                *(f"Prose line {n} about the chart above." for n in range(5)),
                "Class\tCategory",
                "Metal\tSteel Containers",
            ]
        )
    )
    row = passages.anchor("Metal Steel Containers")
    assert row is not None

    assert passages.table_row(row) is None


def test_a_header_repeated_on_a_later_page_is_no_table_row() -> None:
    header = "Material Class\tCovered Material Category\tCollection Method"
    passages = SourcePassages(
        "\n".join(
            [
                "Table 21: Minimum Recyclables List",
                header,
                "Metal\tSteel Containers\tCurbside",
                "Page 103",
                header,
            ]
        )
    )
    repeated = passages.anchor("Page 103 Material Class Covered")
    assert repeated is not None
    assert repeated.text.endswith("Collection Method")

    last = Passage(repeated.end - len(header), repeated.end, header)
    assert passages.table_row(last) is None


def test_a_cell_under_an_empty_heading_reads_alone() -> None:
    passages = SourcePassages(
        "Table 21: Minimum Recyclables List\n"
        + "\tCategory\tMethod\n"
        + "Metal\tSteel Containers\tCurbside"
    )
    row = passages.anchor("Metal Steel Containers Curbside")
    assert row is not None

    assert passages.table_row(row) == (
        "Table 21: Minimum Recyclables List. Metal; Category is Steel"
        + " Containers; Method is Curbside."
    )


def test_a_rows_quote_runs_from_its_category_not_its_class() -> None:
    passages = SourcePassages(_ROWS)
    row = passages.anchor("Metal Steel Containers Curbside")
    after_break = passages.anchor("Metal Aluminum Beverage Containers Curbside")
    assert row is not None
    assert after_break is not None

    quoted = passages.without_class(row)

    assert quoted.text == "Steel Containers\tCurbside"
    assert _ROWS[quoted.start : quoted.end] == quoted.text
    assert passages.without_class(after_break).text == (
        "Aluminum Beverage Containers\tCurbside"
    )
    assert passages.without_class(quoted) == quoted


def test_a_first_cell_that_is_no_class_stays_in_the_quote() -> None:
    passages = SourcePassages(
        "Table 1: Accepted Items\n"
        + "Item\tAccepted\tNotes\n"
        + "Glass jars\tYes\tRinse first"
    )
    row = passages.anchor("Glass jars Yes Rinse first")
    assert row is not None

    assert passages.without_class(row) == row


_LISTS = "\n".join(
    [
        "Recycling Tips",
        "When in doubt, throw it out!",
        "Metals",
        "Accepted",
        "Aluminum beverage cans",
        "Not Accepted",
        "Automotive parts",
        "Scrap metal",
        "Glass",
        "Accepted",
        "Glass jars",
        "Not Accepted",
        "Window or automotive glass",
        "Mirrors",
    ]
)


@pytest.mark.parametrize(
    ("item", "name"),
    [
        ("Aluminum beverage cans", "Metals, Accepted"),
        ("Scrap metal", "Metals, Not Accepted"),
        ("Glass jars", "Glass, Accepted"),
        ("Mirrors", "Glass, Not Accepted"),
    ],
)
def test_a_list_item_is_given_the_list_it_is_under(
    item: str, name: str
) -> None:
    passages = SourcePassages(_LISTS)
    found = passages.anchor(item)
    assert found is not None

    assert passages.list_name(found) == name


_PLASTICS = "\n".join(
    [
        "Plastics",
        "Accepted",
        "Plastic cups",
        "All containers should be empty.",
        "Not Accepted",
        "Straws",
    ]
)


def _texts(lines: tuple[Passage, ...]) -> list[str]:
    return [line.text for line in lines]


def _found(passages: SourcePassages, text: str) -> Passage:
    anchor = passages.best(text)
    assert anchor is not None
    assert anchor.passage.text == text
    return anchor.passage


@pytest.mark.parametrize(
    ("section", "name"),
    [
        ("Metals\nWe take these metals.\nAccepted\nTin cans", "Accepted"),
        ("Metals:\nAccepted:\nTin cans", "Metals, Accepted"),
    ],
)
def test_a_section_ends_where_the_next_ones_lists_begin(
    section: str, name: str
) -> None:
    passages = SourcePassages(f"{_PLASTICS}\n{section}\nNot Accepted\nTanks")

    assert passages.list_name(_found(passages, "Tin cans")) == name
    assert "Tin cans" not in _texts(passages.section("Plastics"))


def test_a_section_without_the_second_list_ends_at_the_next() -> None:
    page = f"Metals\nAccepted\nTin cans\n{_PLASTICS}"
    passages = SourcePassages(page)

    assert _texts(passages.section("Metals")) == [
        "Metals",
        "Accepted",
        "Tin cans",
    ]


def test_a_heading_the_page_does_not_show_leads_nothing() -> None:
    """The note's own section stands in only for a heading that may name
    it; another's name must not spread the note there."""
    page = "Can I recycle foil?\nYes.\nMetals\nCans\nEmpty all cans.\nJars"
    passages = SourcePassages(page)
    note = _found(passages, "Empty all cans.")

    assert passages.section("Metals", note) == ()


@pytest.mark.parametrize(
    "line",
    [
        "Metals - Accepted: Tin cans; Foil.",
        "Metals Accepted: Tin cans; Foil.",
        "Metals. Accepted: Tin cans; Foil.",
    ],
)
def test_a_heading_leads_its_line_however_it_is_set_off(line: str) -> None:
    assert _texts(SourcePassages(line).section("Metals")) == [line]


def test_a_question_inside_a_list_does_not_end_it() -> None:
    page = "Metals\nAccepted\nFoil\nNot sure?\nTin cans\nNot Accepted\nTanks"
    passages = SourcePassages(page)

    assert passages.list_name(_found(passages, "Tin cans")) == (
        "Metals, Accepted"
    )


def test_an_item_deep_in_a_long_list_keeps_its_list() -> None:
    items = "\n".join(f"Plastic thing {n}" for n in range(30))
    page = f"Glass\nAccepted\n{items}\nNot Accepted\nMirrors\n{_PLASTICS}"
    passages = SourcePassages(page)

    window = passages.window(_found(passages, "Plastic thing 29"))

    assert window == "Glass\nAccepted\nPlastic thing 28\nPlastic thing 29"


def test_a_step_is_never_quoted_from_part_of_another_items_line() -> None:
    page = "Glass jars\nDo not remove lids from bottles.\nEmpty all bottles."
    passages = SourcePassages(page)
    jars = _found(passages, "Glass jars")

    assert passages.step_quote("remove lids", jars) is None


def test_a_page_line_beats_a_loose_match_on_the_rules_own_line() -> None:
    page = "Empty spray bottles\nEmpty all bottles."
    passages = SourcePassages(page)
    own = _found(passages, "Empty spray bottles")

    quote = passages.step_quote("Empty all bottles", own)

    assert quote == "Empty all bottles."


def test_an_answer_below_a_list_is_not_on_that_list() -> None:
    page = f"{_LISTS}\nCan I recycle pizza boxes?\nYes, clean pizza boxes."
    passages = SourcePassages(page)
    found = passages.anchor("Yes, clean pizza boxes.")
    assert found is not None

    assert passages.list_name(found) is None
    assert passages.window(found).endswith("Yes, clean pizza boxes.")


def test_a_list_under_no_heading_is_named_alone() -> None:
    page = "These are the items we take in your cart.\nAccepted\nGlass jars"
    passages = SourcePassages(page)
    found = passages.anchor("Glass jars")
    assert found is not None

    assert passages.list_name(found) == "Accepted"


@pytest.mark.parametrize(
    ("item", "window"),
    [
        # The last item of a list never shows the next list's name.
        ("Aluminum beverage cans", "Metals\nAccepted\nAluminum beverage cans"),
        # Nor the next section's heading.
        (
            "Scrap metal",
            "Metals\nNot Accepted\nAutomotive parts\nScrap metal",
        ),
        (
            "Mirrors",
            "Glass\nNot Accepted\nWindow or automotive glass\nMirrors",
        ),
    ],
)
def test_a_list_items_window_is_its_own_list(item: str, window: str) -> None:
    passages = SourcePassages(_LISTS)
    found = passages.anchor(item)
    assert found is not None

    assert passages.window(found) == window


def test_a_window_deep_in_a_list_still_shows_the_lists_name() -> None:
    page = "Metals\nNot Accepted\nCar parts\nTanks\nHangers\nPans\nLids"
    passages = SourcePassages(page)
    found = passages.anchor("Pans")
    assert found is not None

    assert passages.window(found) == "Metals\nNot Accepted\nHangers\nPans\nLids"


_STEPS = "\n".join(
    [
        "Recycle & Compost",
        "Empty prescription bottles",
        "Empty spray bottles",
        "Pizza boxes (recycle the clean part and discard the greasy part)",
        "Rinse every jar before recycling it.",
    ]
)


@pytest.mark.parametrize(
    ("own", "step", "quote"),
    [
        ("Empty spray bottles", "empty the bottles", "Empty spray bottles"),
        (
            "Pizza boxes (recycle the clean part and discard the greasy part)",
            "recycle the clean part",
            "recycle the clean part and discard the greasy part",
        ),
        (
            "Empty spray bottles",
            "Rinse every jar before recycling it",
            "Rinse every jar before recycling it.",
        ),
        # Close to a menu entry, but not on the rule's line or the page.
        ("Empty spray bottles", "recycle the rest", None),
    ],
)
def test_a_step_is_quoted_from_its_own_rules_line_first(
    own: str, step: str, quote: str | None
) -> None:
    passages = SourcePassages(_STEPS)
    found = passages.best(own)
    assert found is not None

    assert passages.step_quote(step, found.passage) == quote


def test_a_line_above_every_list_has_no_list_name() -> None:
    passages = SourcePassages(_LISTS)
    tip = passages.anchor("When in doubt, throw it out!")
    assert tip is not None

    assert passages.list_name(tip) is None


def test_a_line_far_below_a_list_has_no_list_name() -> None:
    page = "\n".join(
        [_LISTS, *(f"Footer link {n}" for n in range(40)), "Call 311"]
    )
    passages = SourcePassages(page)
    footer = passages.anchor("Call 311")
    assert footer is not None

    assert passages.list_name(footer) is None


def test_a_sentence_ending_inside_quotation_marks_ends_there() -> None:
    sentence = (
        "Plastic bags are NOT accepted in the purple carts, even if the bag"
        + " is labeled as \u201crecyclable.\u201d"
    )
    passages = SourcePassages(f"{sentence} There are two main reasons:")

    found = passages.best(sentence)

    assert found is not None
    assert found.passage.text == sentence


@pytest.mark.parametrize(
    ("announcement", "named"),
    [
        ("Compost these items", True),
        ("Please recycle the following:", True),
        ("Do not put these in your cart", True),
        ("NO!", True),
        ("Recycle right", False),
        ("Take your cart in by dark", False),
    ],
)
def test_a_line_announcing_a_list_names_it(
    announcement: str, named: bool
) -> None:
    passages = SourcePassages(f"{announcement}\nin the green cart\nEggshells")

    name = passages.list_name(_found(passages, "Eggshells"))

    assert name == (announcement if named else None)


def test_an_item_is_on_the_nearest_list_announced_above_it() -> None:
    passages = SourcePassages("Compost these items\nEggshells\nNO!\nDiapers")

    assert passages.list_name(_found(passages, "Diapers")) == "NO!"


def test_a_line_far_below_an_announcement_is_not_on_its_list() -> None:
    stray = "\n".join(f"Fact {n}" for n in range(30))
    passages = SourcePassages(f"Compost these items\n{stray}\nToys")

    assert passages.list_name(_found(passages, "Toys")) is None


@pytest.mark.parametrize(
    "heading",
    ["Not allowed", "Keep these out", "Never compost:", "Items not accepted"],
)
def test_a_refusing_line_ends_the_list_announced_above_it(heading: str) -> None:
    passages = SourcePassages(
        f"Compost these items\nEggshells\n{heading}\nDiapers"
    )

    assert passages.list_name(_found(passages, "Diapers")) is None


@pytest.mark.parametrize(
    "line",
    [
        "4 feet maximum, no larger than",
        "No more than 3 gallons",
        "No longer than 4 feet",
        "* * *",
    ],
)
def test_a_line_that_refuses_nothing_does_not_end_the_list_above_it(
    line: str,
) -> None:
    passages = SourcePassages(f"Compost these items\nLeaves\n{line}\nBrush")

    name = passages.list_name(_found(passages, "Brush"))

    assert name == "Compost these items"


@pytest.mark.parametrize("banner", ["NO TRASH", "NO TRASH • NO BASURA"])
def test_no_trash_beside_an_announcement_does_not_end_its_list(
    banner: str,
) -> None:
    passages = SourcePassages(
        f"Compost these items\nCOMPOST\n{banner}\nEggshells"
    )

    name = passages.list_name(_found(passages, "Eggshells"))

    assert name == "Compost these items"


@pytest.mark.parametrize(
    "lines",
    [
        ("Eggshells", "Leaves", "NO TRASH"),
        ("Cans, bottles, paper", "NO TRASH"),
        ("COMPOST", "No trash or plastic bags"),
        ("COMPOST", "No garbage, plastic bags,"),
        ("Cans", "Prohibido | Not allowed"),
        ("NO TRASH", "Cans"),
        ("Cans", "Landfill"),
        ("Cans", "Garbage cart"),
        ("Cans", "Trash only"),
        ("Cans", "TRASH | BASURA"),
    ],
)
def test_a_line_that_may_open_a_refused_list_ends_the_one_above(
    lines: tuple[str, ...],
) -> None:
    page = "\n".join(("Recycle these items", *lines, "Garden hoses"))
    passages = SourcePassages(page)

    assert passages.list_name(_found(passages, "Garden hoses")) is None


def test_a_refusing_line_said_in_two_languages_ends_the_list() -> None:
    refusal = "No plastic bags in the recycling! | ¡No bolsas de plástico!"
    passages = SourcePassages(f"Recycle these items\nCans\n{refusal}\nToys")

    assert passages.list_name(_found(passages, "Toys")) is None


def test_an_item_below_a_flyers_drawings_is_on_the_announced_list() -> None:
    stray = "\n".join(f"Fact {n}" for n in range(27))
    passages = SourcePassages(f"Compost these items\n{stray}\nBrush")

    name = passages.list_name(_found(passages, "Brush"))

    assert name == "Compost these items"


def test_an_announcement_names_no_list_on_a_page_of_named_sections() -> None:
    page = "Compost these items\nToys\nMetals\nAccepted\nCans"
    passages = SourcePassages(page)

    assert passages.list_name(_found(passages, "Toys")) is None
