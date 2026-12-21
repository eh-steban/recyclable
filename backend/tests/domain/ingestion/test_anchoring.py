"""Anchoring finds the source passage a model's stated support rewords."""

from src.domain.ingestion.anchoring import (
    ANCHOR_MIN_RATIO,
    MAX_WINDOW_CHARS,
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


def test_a_sentence_ending_inside_quotation_marks_ends_there() -> None:
    sentence = (
        "Plastic bags are NOT accepted in the purple carts, even if the bag"
        + " is labeled as \u201crecyclable.\u201d"
    )
    passages = SourcePassages(f"{sentence} There are two main reasons:")

    found = passages.best(sentence)

    assert found is not None
    assert found.passage.text == sentence
