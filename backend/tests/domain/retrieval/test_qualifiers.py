"""Which of a material's qualified lines the item's own words name."""

import pytest

from src.domain.knowledge_base.rule import AcceptedStatus, Disposition, Rule
from src.domain.retrieval.qualifiers import picks_line
from tests.utils.builders.knowledge_base import make_material, make_rule


def _lines(
    *qualifiers: str, rejected: tuple[str, ...] = ()
) -> dict[str, tuple[Rule, ...]]:
    return {
        q: (
            make_rule(
                qualifier=q,
                accepted_status=AcceptedStatus.REJECTED
                if q in rejected
                else AcceptedStatus.ACCEPTED,
                disposition=Disposition.LANDFILL
                if q in rejected
                else Disposition.CURBSIDE_RECYCLE,
            ),
        )
        for q in qualifiers
    }


_BOXES = ("cereal or cracker", "frozen food", "gift or shoe")
_CARTONS = ("dairy milk, nut milk or juice", "milk")


@pytest.mark.parametrize(
    ("item", "qualifiers", "expected"),
    [
        ("cereal box", _BOXES, "cereal or cracker"),
        ("shoe boxes", _BOXES, "gift or shoe"),
        ("box", _BOXES, None),
        ("cereal and gift box", _BOXES, None),
        # "Dairy milk" is not said whole.
        ("milk carton", _CARTONS, "milk"),
        ("juice carton", _CARTONS, "dairy milk, nut milk or juice"),
        ("non-milk carton", _CARTONS, None),
        # A size is no nearer for sharing its unit.
        ("10 gallon bucket", ("up to 5 gallons",), None),
        ("bucket up to 5 gallons", ("up to 5 gallons",), "up to 5 gallons"),
        ("numbered tub", ("without a numbered stamp",), None),
    ],
)
def test_the_items_words_pick_the_one_line_they_name(
    item: str, qualifiers: tuple[str, ...], expected: str | None
) -> None:
    lines = _lines(*qualifiers)

    picked = picks_line(lines, item, make_material(canonical_name="bin"))

    assert picked == (expected and lines[expected])


@pytest.mark.parametrize(
    ("material", "item", "qualifier"),
    [
        ("pizza box", "clean pizza box", "greasy pizza box"),
        ("paper clip", "paper clip", "attached to paper"),
        ("lid", "loose jar lid", "attached to bottle or jar"),
        ("paperboard box", "pet food box", "frozen food"),
        ("pizza box", "pizza box", "pizza"),
    ],
)
def test_a_line_is_not_picked_by_part_of_its_words_or_the_items_own_name(
    material: str, item: str, qualifier: str
) -> None:
    lines = _lines(qualifier)

    picked = picks_line(lines, item, make_material(canonical_name=material))

    assert picked is None


def test_no_word_picks_between_lines_that_differ_on_what_to_do() -> None:
    lines = _lines("dry", "wet", rejected=("wet",))

    assert picks_line(lines, "dry box", make_material()) is None
