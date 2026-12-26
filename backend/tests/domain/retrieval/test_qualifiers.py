"""Which of a material's qualified lines the item's own words name."""

import pytest

from src.domain.knowledge_base.rule import AcceptedStatus, Disposition, Rule
from src.domain.knowledge_base.words import words_of
from src.domain.retrieval.qualifiers import (
    names_word,
    pick_rules,
    picks_line,
    read_words,
)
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


def test_a_rule_on_the_state_outweighs_one_that_only_mentions_it() -> None:
    clean = make_rule(preparation_steps=("discard the greasy portion",))
    greasy = make_rule(qualifier="greasy", disposition=Disposition.COMPOST)

    assert pick_rules([clean, greasy], ["greasy"]) == (greasy,)
    assert pick_rules([clean, greasy], []) == (clean,)
    assert pick_rules([clean], ["greasy"]) == (clean,)


def test_a_rule_for_the_opposite_state_does_not_outweigh_a_refusal() -> None:
    clean = make_rule(qualifier="non-greasy")
    refusal = make_rule(source_quote="No greasy boxes")

    assert pick_rules([clean, refusal], ["greasy"]) == (refusal,)


def test_a_refusal_on_another_of_the_words_is_kept() -> None:
    shredded = make_rule(qualifier="shredded")
    wet = make_rule(
        source_quote="No wet or soiled paper",
        accepted_status=AcceptedStatus.REJECTED,
    )

    assert pick_rules([shredded, wet], ["wet", "shredded"]) == (shredded, wet)


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("Un-coated paper plates", "coated"),
        ("Cardboard (except wax coated)", "coated"),
        ("Items should be empty and free of food residue", "food"),
        ("Paper cups, no plastic lids", "plastic"),
    ],
)
def test_a_line_that_takes_an_item_does_not_name_what_it_rules_out(
    text: str, word: str
) -> None:
    assert not names_word(make_rule(source_quote=text), word)
    assert not names_word(make_rule(preparation_steps=(text,)), word)
    refusal = make_rule(
        source_quote=text, accepted_status=AcceptedStatus.REJECTED
    )
    assert names_word(refusal, word)


def test_a_line_names_what_follows_the_clause_that_rules_out() -> None:
    line = make_rule(source_quote="No lids, coated cups; un-coated plates")

    assert names_word(line, "coated")
    assert names_word(line, "plates")


@pytest.mark.parametrize(
    ("words", "picked"),
    [
        (["5"], ["up to 5 gallons"]),
        (["over", "5"], ["up to 5 gallons", "over 5 gallons"]),
        (["larger", "5"], ["up to 5 gallons", "over 5 gallons"]),
    ],
)
def test_a_size_is_not_named_by_the_line_for_bigger_ones(
    words: list[str], picked: list[str]
) -> None:
    lines = [
        make_rule(qualifier="up to 5 gallons"),
        make_rule(
            qualifier="over 5 gallons",
            accepted_status=AcceptedStatus.REJECTED,
        ),
    ]

    rules = pick_rules(lines, words)

    assert isinstance(rules, tuple)
    assert [rule.qualifier for rule in rules] == picked


@pytest.mark.parametrize(
    ("item", "picked"),
    [
        ("plastic bucket, 5 gallons", ["up to 5 gallons"]),
        ("5 gal bucket", ["up to 5 gallons"]),
        ("5-gallon bucket", ["up to 5 gallons"]),
        ("4 gallons bucket", ["up to 5 gallons"]),
        ("bucket no larger than 5 gallon", ["up to 5 gallons"]),
        ("bucket not exceeding 5 gallons", ["up to 5 gallons"]),
        ("two 5 gallon buckets", ["up to 5 gallons"]),
        ("6.5 gallon bucket", ["over 5 gallons"]),
        ("5.5 gallon bucket", ["over 5 gallons"]),
        ("5 1/2 gallon bucket", ["over 5 gallons"]),
        ("5\u00bd gallon bucket", ["over 5 gallons"]),
        ("5 and a half gallon bucket", ["over 5 gallons"]),
        ("5+ gallon bucket", ["over 5 gallons"]),
        (">5 gal bucket", ["over 5 gallons"]),
        ("5-10 gallon bucket", ["over 5 gallons"]),
        ("5 to 10 gallon bucket", ["over 5 gallons"]),
        ("5 gallon plus bucket", ["over 5 gallons"]),
        ("exceeding 5 gallon bucket", ["over 5 gallons"]),
        ("10 gallons bucket", ["over 5 gallons"]),
        ("bigger than 5 gallon bucket", ["over 5 gallons"]),
        ("6.5 US gallon bucket", ["over 5 gallons"]),
        ("5-6 US gallon bucket", ["over 5 gallons"]),
        ("5 and 3/4 gallon bucket", ["over 5 gallons"]),
        ("in excess of 5 gallon bucket", ["over 5 gallons"]),
        ("\u22655 gallon bucket", ["over 5 gallons"]),
        ("5 gallon and up bucket", ["over 5 gallons"]),
        ("minimum 5 gallon bucket", ["over 5 gallons"]),
        ("3-5 gallon bucket", ["up to 5 gallons"]),
        ("half full 5 gallon bucket", ["up to 5 gallons"]),
        ("5 gallon bucket with more than one lid", ["up to 5 gallons"]),
        ("up to 5 gallons bucket", ["up to 5 gallons"]),
        ("2 5-gallon buckets", ["up to 5 gallons"]),
        ("6 5 gallon buckets", ["up to 5 gallons"]),
    ],
)
def test_a_stated_size_picks_the_side_of_the_limit_it_is_on(
    item: str, picked: list[str]
) -> None:
    lines = [
        make_rule(qualifier="up to 5 gallons"),
        make_rule(
            qualifier="over 5 gallons",
            accepted_status=AcceptedStatus.REJECTED,
        ),
    ]
    checked = [w for w in words_of(item) if not w.startswith("bucket")]

    read = read_words(checked, {"up", "over", "5", "gallons"}, lines, item)
    rules = pick_rules(lines, read.qualifiers)

    assert isinstance(rules, tuple)
    # The line that takes it may stay beside the one that refuses it.
    assert picked[0] in [rule.qualifier for rule in rules]
    assert ("over 5 gallons" in [r.qualifier for r in rules]) == (
        picked == ["over 5 gallons"]
    )


@pytest.mark.parametrize(
    "item",
    ["bucket 6.5", "6,5 gallon bucket", "bucket 5", "6 x 5 gallon bucket"]
    + ["over 4 gallon bucket", "less than 6 gallon bucket", "5x7 gallon pail"]
    + ["#5 bucket"],
)
def test_a_size_not_plainly_read_picks_no_line(item: str) -> None:
    lines = [
        make_rule(qualifier="up to 5 gallons"),
        make_rule(qualifier="over 5 gallons"),
    ]

    read = read_words(
        words_of(item), {"up", "over", "than", "5", "gallons"}, lines, item
    )

    assert read.qualifiers == ()


def test_bigger_than_a_size_reads_as_over_it() -> None:
    line = make_rule(qualifier="over 5 gallons")

    sized = read_words(["bigger", "5"], {"over", "5", "gallons"}, [line])
    plain = read_words(["bigger"], {"over"}, [line])

    assert sized.qualifiers == ("over", "5")
    assert plain.unrecognized == ("bigger",)
