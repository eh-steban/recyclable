"""The words of a line that name each of its items (D55, D58)."""

import pytest

from src.domain.ingestion.line_items import item_words

_CUTLERY = ("plastic cutlery", "plastic straw")
_SCHOOL = ("loose-leaf paper", "copy paper", "typing paper", "note pad")
_SCHOOL_LINE = (
    "School supplies: loose-leaf paper, copy and typing paper, note pads"
)
_CONTAINERS = ("plastic container", "plastic bottle", "plastic cup")


@pytest.mark.parametrize(
    ("line", "material", "materials", "words"),
    [
        # What it is made of comes along: a straw can be steel or paper.
        ("Plastic cutlery and straws", _CUTLERY[1], _CUTLERY, "Plastic straws"),
        (
            "Plastic cutlery and straws",
            _CUTLERY[0],
            _CUTLERY,
            "Plastic cutlery",
        ),
        (
            "Window or automotive glass",
            "window glass",
            ("window glass", "automotive glass"),
            "Window glass",
        ),
        (
            "Propane and other metal tanks",
            "propane tank",
            ("propane tank", "metal tank"),
            "Propane tanks",
        ),
        (_SCHOOL_LINE, "copy paper", _SCHOOL, "copy paper"),
        (_SCHOOL_LINE, "note pad", _SCHOOL, "note pads"),
        (
            "We accept plastic containers, like bottles and cups.",
            "plastic cup",
            _CONTAINERS,
            "plastic cups",
        ),
        ("Pots and pans", "metal pan", ("metal pot", "metal pan"), "pans"),
        (
            "Household cleaners and batteries",
            "household battery",
            ("household cleaner", "household battery"),
            "Household batteries",
        ),
        (
            "We take metal such as cans and trays.",
            "metal can",
            ("metal can", "metal tray"),
            "metal cans",
        ),
        # Only the shared word is there: the line's other item is not it.
        (
            "Glass bottles and platters",
            "glass dish",
            ("glass bottle", "glass dish"),
            None,
        ),
        ("Pots and pans", "skillet", ("metal pot", "skillet"), None),
    ],
)
def test_an_item_is_named_by_its_own_part_of_the_line(
    line: str, material: str, materials: tuple[str, ...], words: str | None
) -> None:
    assert item_words(line, material, materials) == words
