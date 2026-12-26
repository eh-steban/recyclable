"""The words of a line that name each of its items (D55, D58)."""

import pytest

from src.domain.ingestion.line_items import (
    bare_name,
    item_words,
    own_part,
    pairs_apart,
)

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


@pytest.mark.parametrize(
    ("line", "material", "name"),
    [
        ("Postcards", "paper postcard", "postcard"),
        # Always paper, so "magazine" already is its whole name.
        ("Magazines", "paper magazine", None),
        ("Newspapers, postcards and mail", "paper postcard", "postcard"),
        ("Clean, dry phone books", "paper phone book", "phone book"),
        (
            "Glossy ads, phone books (remove paper sleeves), postcards",
            "paper postcard",
            "postcard",
        ),
        ("Loose-leaf paper, note pads", "paper note pad", "note pad"),
        ("Scrap metal", "scrap metal", None),
        # The line itself says paper, so the bare word may mean another.
        ("Paper towels", "paper towel", None),
        ("Paper bags and envelopes", "paper envelope", None),
        ("Clean plastic cutlery and gloves", "plastic glove", None),
        ("Gloves (plastic)", "plastic glove", None),
        # Here paper is the heading, or an item of its own.
        ("Paper: newspapers, postcards", "paper postcard", "postcard"),
        ("Cardboard, postcards, phone books", "paper postcard", "postcard"),
        ("Office paper and postcards", "paper postcard", "postcard"),
        ("Paper bags, postcards", "paper postcard", "postcard"),
        # A cup or a straw comes in many substances.
        ("Cups", "plastic cup", None),
        ("Straws", "plastic straw", None),
        ("Automotive parts", "metal automotive part", None),
        ("Coffee pods", "plastic coffee machine", None),
        ("Books", "book", None),
        ("Glass", "glass", None),
    ],
)
def test_the_bare_name_is_one_the_line_writes(
    line: str, material: str, name: str | None
) -> None:
    assert bare_name(line, material) == name


_FOOD = "Dairy, Fruits & Vegetables, Prepared Food, Spoiled or Moldy Food"
_FOODS = ("dairy", "fruit", "vegetable", "prepared food", "food")
_CANS = "Aluminum & Steel Cans, Glass Bottles, Plastic Bottles, Aerosol Cans"
_CAN_LINE_ITEMS = ("aerosol can", "glass bottle", "metal can", "plastic bottle")
_TOWELS = "Paper Towels, Napkins, Paper Tea Bags"
_TOWEL_ITEMS = ("paper towel", "paper napkin", "paper tea bag")
_BOTTLES = "Food And Beverage Glass Bottles, Cans"
_PAPER = "Cardboard (flattened), Un-coated Paper Plates, Napkins, Pizza Boxes"
_PAPERS = ("cardboard", "paper plate", "paper napkin", "pizza box")


@pytest.mark.parametrize(
    ("line", "material", "materials", "part"),
    [
        (_FOOD, "dairy", _FOODS, "Dairy"),
        (_FOOD, "fruit", _FOODS, "Fruits & Vegetables"),
        (_FOOD, "prepared food", _FOODS, "Prepared Food"),
        (_FOOD, "food", _FOODS, "Spoiled or Moldy Food"),
        (_CANS, "metal can", _CAN_LINE_ITEMS, "Aluminum & Steel Cans"),
        (_CANS, "plastic bottle", _CAN_LINE_ITEMS, "Plastic Bottles"),
        (_PAPER, "cardboard", _PAPERS, "Cardboard (flattened)"),
        (_PAPER, "paper plate", _PAPERS, "Un-coated Paper Plates"),
        (_PAPER, "paper napkin", _PAPERS, "Napkins"),
        (_TOWELS, "paper napkin", _TOWEL_ITEMS, "Napkins"),
        (_BOTTLES, "metal can", ("glass bottle", "metal can"), "Cans"),
    ],
)
def test_a_flyers_list_is_quoted_by_the_items_own_part(
    line: str, material: str, materials: tuple[str, ...], part: str
) -> None:
    assert own_part(line, material, materials) == part


_THREE = ("foam cup", "plastic bag", "diaper")
_CONTAINERS_OF = ("plastic bottle", "metal can", "glass jar")


@pytest.mark.parametrize(
    ("line", "materials"),
    [
        ("Prohibited items: Foam Cups, Plastic Bags, Diapers", _THREE),
        ("Trash: Foam Cups, Plastic Bags, Diapers", _THREE),
        ("Non-recyclable: Foam Cups, Plastic Bags, Diapers", _THREE),
        ("No Foam Cups, Plastic Bags, Diapers", _THREE),
        ("Avoid Foam Cups, Plastic Bags, Diapers", _THREE),
        ("We Cannot Recycle Foam Cups, Plastic Bags, Diapers", _THREE),
        ("Foam Cups, Plastic Bags, Diapers (not accepted)", _THREE),
        ("Foam Cups, Plastic Bags, Diapers Prohibited", _THREE),
        ("Foam Cups, Plastic Bags, Diapers - to the Depot", _THREE),
        ("Foam cups, plastic bags, diapers", _THREE),
        ("Empty Bottles, Cans, Jars", _CONTAINERS_OF),
        ("Plastic bottles, cans, jars", _CONTAINERS_OF),
        ("Bottles, Cans, Jars, Rinsed", _CONTAINERS_OF),
        ("Milk, Juice Cartons", ("milk carton", "juice carton")),
        (
            "Aluminum Cans, Aluminum Foil, Steel Cans",
            ("metal can", "aluminum foil"),
        ),
        ("Foam Cups", ("foam cup", "foam")),
        ("Foam Cups, Plates, Trays", ("foam plate", "foam cup", "foam tray")),
        ("Aerosol Cans, Glass Jars", ("metal can", "aerosol can", "glass jar")),
        ("Wax Paper, Newspaper", ("paper", "wax paper", "newspaper")),
        ("Leaves, Grass, Brush In Paper Bags", ("leaf", "grass", "paper bag")),
        ("Dairy, Meat, No Food", ("dairy", "meat", "food")),
        ("Paper: Cups, Plates, Napkins", ("cup", "plate", "napkin", "paper")),
    ],
)
def test_a_line_that_may_say_something_of_all_its_items_is_quoted_whole(
    line: str, materials: tuple[str, ...]
) -> None:
    assert own_part(line, materials[0], materials) is None


@pytest.mark.parametrize(
    ("line", "materials", "apart"),
    [
        (
            "Dairy, Fruits & Vegetables, Meat & Bones",
            ("dairy", "fruit", "vegetable", "meat", "bone"),
            "Dairy, Fruits, Vegetables, Meat, Bones",
        ),
        # A word the pair shares is written with each.
        (
            "Aluminum & Steel Cans, Glass Bottles",
            ("aluminum can", "steel can", "glass bottle"),
            "Aluminum Cans, Steel Cans, Glass Bottles",
        ),
        # One item with two words on it is not two items.
        (
            "Food & Beverage Cartons, Magazines",
            ("carton", "paper magazine"),
            "Food & Beverage Cartons, Magazines",
        ),
        (
            "Food & Beverage Cartons, Food Scraps",
            ("carton", "food scrap"),
            "Food & Beverage Cartons, Food Scraps",
        ),
        ("Fruits & Vegetables", ("fruit",), "Fruits & Vegetables"),
        ("Tubs & Jugs", ("plastic tub", "plastic jug"), "Tubs, Jugs"),
    ],
)
def test_a_pair_is_written_as_two_items_when_the_line_has_a_rule_on_each(
    line: str, materials: tuple[str, ...], apart: str
) -> None:
    assert pairs_apart(line, materials) == apart


@pytest.mark.parametrize(
    "line",
    [
        "Aluminum & Steel Cans (empty)",
        "Aluminum & Steel Cans - no lids",
        "Aluminum & Steel Cans & Lids",
        "No Aluminum & Steel Cans",
        "Accepted: Aluminum & Steel Cans",
    ],
)
def test_a_line_that_says_more_than_names_keeps_its_pair(line: str) -> None:
    materials = ("aluminum can", "steel can", "aluminum lid")

    assert pairs_apart(line, materials) == line
