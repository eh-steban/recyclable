"""Finding the stored material a proposed one names (D36)."""

from src.domain.ingestion.material_match import slug_for, stored_material_for
from tests.utils.builders.knowledge_base import make_material

_ALUMINUM = make_material(
    slug="aluminum-cans", canonical_name="Aluminum beverage can"
)
_CARTON = make_material(slug="carton", canonical_name="Carton")


def test_a_slug_is_the_name_lower_cased_and_hyphenated() -> None:
    assert slug_for("Steel can") == "steel-can"
    assert slug_for("  plastic bottle (#1) ") == "plastic-bottle-1"


def test_a_linked_slug_finds_its_material_whatever_the_name() -> None:
    found = stored_material_for(
        "aluminum can", "aluminum-cans", [_CARTON, _ALUMINUM]
    )

    assert found == _ALUMINUM


def test_an_unlinked_name_finds_the_material_of_that_name_or_slug() -> None:
    assert stored_material_for("carton", None, [_ALUMINUM, _CARTON]) == _CARTON
    assert (
        stored_material_for("aluminum beverage can", None, [_ALUMINUM])
        == _ALUMINUM
    )


def test_an_unknown_name_finds_nothing() -> None:
    assert stored_material_for("glass jar", None, [_ALUMINUM, _CARTON]) is None


def test_a_linked_slug_not_stored_finds_nothing() -> None:
    assert stored_material_for("carton", "no-such-slug", [_CARTON]) is None
