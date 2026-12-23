"""Where a material's name stands in the two trees (D58)."""

import pytest

from src.domain.knowledge_base.material import MaterialCategory
from src.domain.knowledge_base.taxonomy import (
    Kind,
    belongs,
    classes_named,
    kind_of,
    same_substance,
    singular,
    varies,
)


@pytest.mark.parametrize(
    ("name", "form", "made_of"),
    [
        ("plastic straw", "straw", "plastic"),
        ("Paper Cups", "cup", "paper"),
        ("corrugated cardboard box", "box", "cardboard"),
        ("PS nursery container", "nursery container", "ps"),
        # Nothing follows the word, so the whole name is the item.
        ("scrap metal", "scrap metal", "metal"),
        ("wine glass", "wine glass", "glass"),
        ("pet food can", "pet food can", None),
        ("polypropylene tub", "tub", "polypropylene"),
        # A name that does not say is not guessed at.
        ("pan", "pan", None),
        ("light bulb", "light bulb", None),
    ],
)
def test_a_name_is_read_into_what_it_is_and_what_it_is_made_of(
    name: str, form: str, made_of: str | None
) -> None:
    assert kind_of(name) == Kind(form, made_of)


@pytest.mark.parametrize(
    ("material", "wider", "expected"),
    [
        ("plastic cup", "plastic container", True),
        ("HDPE jug", "plastic container", True),
        ("plastic clam-shell container", "plastic container", True),
        ("aluminum can", "metal container", True),
        ("plastic bottle", "bottle", True),
        ("glass bottle", "bottle", True),
        ("plastic knives", "plastic cutlery", True),
        ("Christmas light", "tangling item", True),
        ("cardboard box", "cardboard", True),
        ("paper bag", "cardboard", False),
        ("glass bottle", "plastic container", False),
        ("paper cup", "plastic container", False),
        ("plastic straw", "plastic container", False),
        ("non-container plastic", "plastic container", False),
        # A class is no member of the narrower one.
        ("plastic container", "plastic cup", False),
        ("metal can", "aluminum can", False),
    ],
)
def test_a_class_holds_items_of_its_sort_made_of_its_substance(
    material: str, wider: str, *, expected: bool
) -> None:
    assert belongs(kind_of(material), kind_of(wider)) is expected


def test_an_item_of_unsaid_substance_is_left_to_the_caller() -> None:
    jar, plastics = kind_of("jar"), kind_of("plastic container")

    assert not belongs(jar, plastics)
    assert belongs(jar, plastics, unsaid=True)
    assert not belongs(kind_of("straw"), plastics, unsaid=True)


def test_a_sentence_names_only_classes_and_boxes() -> None:
    assert classes_named("All containers should be empty.") == (
        Kind("container"),
    )
    assert classes_named("Flatten all cardboard boxes.") == (Kind("box"),)
    assert classes_named(
        "All cardboard and paperboard boxes should be flattened."
    ) == (Kind("box"),)
    # Mentioned, but not what the sentence is about.
    assert not classes_named("Place all items loose in the recycling container")
    assert classes_named("Lids may stay on bottles.") == ()


def test_steel_is_a_metal_and_no_aluminum() -> None:
    assert same_substance("steel", "metal")
    assert same_substance("metal", "steel")
    assert not same_substance("steel", "aluminum")


def test_any_metal_may_be_called_tin() -> None:
    assert same_substance("tin", "aluminum")
    assert not same_substance("tin", "plastic")


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("batteries", "battery"),
        ("pies", "pie"),
        ("dishes", "dish"),
        ("glasses", "glass"),
        ("boxes", "box"),
        ("envelopes", "envelope"),
        ("glass", "glass"),
        ("gas", "gas"),
    ],
)
def test_a_plural_is_read_as_its_singular(word: str, expected: str) -> None:
    assert singular(word) == expected


@pytest.mark.parametrize(
    ("name", "category"),
    [
        ("steel can", MaterialCategory.METAL),
        ("PET bottle", MaterialCategory.PLASTIC),
        ("paperboard box", MaterialCategory.PAPER),
        ("wood pallet", MaterialCategory.OTHER),
        ("pan", MaterialCategory.OTHER),
    ],
)
def test_the_category_is_the_widest_substance(
    name: str, category: MaterialCategory
) -> None:
    assert kind_of(name).category is category


@pytest.mark.parametrize(
    ("form", "expected"),
    [
        ("bag", True),
        ("cup", True),
        ("coffee cup", True),
        ("automotive part", True),
        ("chip bag", False),
        ("spray bottle", False),
        ("shopping bag", True),
        ("takeout container", True),
        ("magazine", False),
    ],
)
def test_a_form_that_leaves_the_item_open_varies(
    form: str, expected: bool
) -> None:
    assert varies(form) is expected
