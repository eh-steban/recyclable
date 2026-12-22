"""Extraction scorer, its report, and its reference runs (AC-13 to AC-15).

Most runs score against a small inline eval set built in the test; the
reference runs also score against the real case files.
"""

from dataclasses import replace
from datetime import date

import pytest

from src.domain.ingestion.jev import JevAnswer, JevRead
from tests.regression.extraction_scoring import (
    MAX_INVENTED_RULES,
    MIN_ANCHORED_SHARE,
    MIN_FIELDS_RIGHT_SHARE,
    MIN_FOUND_SHARE,
    ExtractedAlias,
    ExtractedRule,
    JudgedRule,
    calibrate,
    format_calibration,
    format_report,
    render_expected_output,
    score_extraction,
)
from tests.regression.extraction_set import (
    EvalSource,
    ExpectedAlias,
    ExpectedRule,
    ExtractionSet,
    load_extraction_set,
)

_PAGE = "https://example.gov/accepted"
_FAQ = "https://example.gov/faq"
_PAGE_TEXT = (
    "Aluminum beverage cans; Tin and steel cans, like soup, fruit,"
    + " vegetable, and pet food cans. All items should be empty and free"
    + " of food residue. Glass jars. Remove lids. Plastic bags are not"
    + " accepted."
)
_FAQ_TEXT = "Can I recycle pizza boxes? Yes, non-greasy pizza boxes are."


def _source(url: str, text: str) -> EvalSource:
    return EvalSource(
        url=url,
        title="Accepted for Recycling",
        checked_on=date(2026, 12, 2),
        layer="local",
        pages=None,
        text=text,
    )


def _expected(
    rule_id: str,
    material: str,
    quote: str,
    accepted_status: str = "accepted",
    disposition: str = "recycling",
    preparation: tuple[str, ...] = (),
    source: str = _PAGE,
) -> ExpectedRule:
    return ExpectedRule(
        id=rule_id,
        source=source,
        case_types=("rule",),
        verified=True,
        material=material,
        quote=quote,
        accepted_status=accepted_status,
        disposition=disposition,
        preparation=preparation,
        effective_from=None,
    )


def _output(
    material: str,
    quote: str | None,
    accepted_status: str = "accepted",
    disposition: str = "recycling",
    preparation: tuple[str, ...] = (),
    source: str = _PAGE,
) -> ExtractedRule:
    return ExtractedRule(
        source=source,
        material=material,
        quote=quote,
        accepted_status=accepted_status,
        disposition=disposition,
        preparation=preparation,
        effective_from=None,
    )


def _set(
    rules: tuple[ExpectedRule, ...],
    aliases: tuple[ExpectedAlias, ...] = (),
) -> ExtractionSet:
    return ExtractionSet(
        rules=rules,
        aliases=aliases,
        catch_alls=(),
        sources=(_source(_PAGE, _PAGE_TEXT), _source(_FAQ, _FAQ_TEXT)),
    )


_ALUMINUM = _expected("aluminum-can", "aluminum can", "Aluminum beverage cans")
_STEEL = _expected(
    "steel-can",
    "steel can",
    "Tin and steel cans, like soup, fruit, vegetable, and pet food cans",
    preparation=("All items should be empty",),
)
_JAR = _expected(
    "glass-jar", "glass jar", "Glass jars", preparation=("Remove lids",)
)
_BAG = _expected(
    "plastic-bag",
    "plastic bag",
    "Plastic bags are not accepted",
    accepted_status="rejected",
    disposition="trash",
)
_PIZZA = _expected(
    "pizza-box",
    "pizza box",
    "non-greasy pizza boxes are",
    accepted_status="conditional",
    source=_FAQ,
)
_FIVE_RULES = (_ALUMINUM, _STEEL, _JAR, _BAG, _PIZZA)


def _matching_output() -> list[ExtractedRule]:
    return [
        _output("aluminum can", "Aluminum beverage cans"),
        _output(
            "steel can",
            "Tin and steel cans, like soup, fruit, vegetable, and pet food",
            preparation=("All items should be empty and free of food",),
        ),
        _output("glass jar", "Glass jars", preparation=("Remove lids.",)),
        _output(
            "plastic bag",
            "Plastic bags are not accepted.",
            accepted_status="rejected",
            disposition="trash",
        ),
        _output(
            "pizza box",
            "non-greasy pizza boxes",
            accepted_status="conditional",
            source=_FAQ,
        ),
    ]


# -- the bar -------------------------------------------------------------------


def test_bar_constants_are_d6s_bar() -> None:
    assert MAX_INVENTED_RULES == 0
    assert MIN_ANCHORED_SHARE == 1.0
    assert MIN_FOUND_SHARE == 0.85
    assert MIN_FIELDS_RIGHT_SHARE == 0.9


def test_matching_output_clears_the_bar_with_every_share_full() -> None:
    report = score_extraction(_set(_FIVE_RULES), _matching_output())

    assert report.invented == ()
    assert report.missed_ids == ()
    assert (report.anchored.count, report.anchored.total) == (5, 5)
    assert (report.found.count, report.found.total) == (5, 5)
    assert (report.fields_right.count, report.fields_right.total) == (25, 25)
    assert report.wrong_fields == ()
    assert report.clears_bar is True


# -- AC-14: an invented rule ---------------------------------------------------


def test_rule_quoting_no_expected_line_is_invented() -> None:
    output = [
        *_matching_output(),
        _output("aerosol can", "Remove lids"),
    ]

    report = score_extraction(_set(_FIVE_RULES), output)

    assert [r.material for r in report.invented] == ["aerosol can"]
    assert report.missed_ids == ()
    assert report.clears_bar is False


def test_rule_on_a_listed_material_quoting_no_expected_line_is_invented() -> (
    None
):
    output = [_output("aluminum can", "Glass jars")]

    report = score_extraction(_set((_ALUMINUM,)), output)

    assert [r.material for r in report.invented] == ["aluminum can"]
    assert report.missed_ids == ("aluminum-can",)


def test_second_rule_quoting_a_paired_line_is_invented() -> None:
    output = [
        *_matching_output(),
        _output("aerosol can", "Aluminum beverage cans"),
    ]

    report = score_extraction(_set(_FIVE_RULES), output)

    assert [r.material for r in report.invented] == ["aerosol can"]
    assert report.missed_ids == ()
    assert report.clears_bar is False


def test_rule_on_a_listed_material_from_another_source_is_invented() -> None:
    output = [
        *_matching_output(),
        _output("aluminum can", "Can I recycle pizza boxes?", source=_FAQ),
    ]

    report = score_extraction(_set(_FIVE_RULES), output)

    assert [(r.source, r.material) for r in report.invented] == [
        (_FAQ, "aluminum can")
    ]


def test_second_output_rule_for_one_expected_rule_is_invented() -> None:
    output = [*_matching_output(), _output("Glass Jar", "Glass jars")]

    report = score_extraction(_set(_FIVE_RULES), output)

    assert [r.material for r in report.invented] == ["Glass Jar"]
    assert (report.found.count, report.found.total) == (5, 5)


def test_material_matches_case_folded() -> None:
    output = [_output("ALUMINUM  Can", "Aluminum beverage cans")]

    report = score_extraction(_set((_ALUMINUM,)), output)

    assert report.invented == ()
    assert report.missed_ids == ()
    assert report.wrong_fields == ()


def test_a_naming_difference_is_one_wrong_field() -> None:
    output = _matching_output()
    output[1] = replace(output[1], material="tin and steel can")

    report = score_extraction(_set(_FIVE_RULES), output)

    assert report.invented == ()
    assert report.missed_ids == ()
    assert report.wrong_fields == ("steel-can: material",)
    assert (report.fields_right.count, report.fields_right.total) == (24, 25)


# -- a missed rule -------------------------------------------------------------


def test_expected_rule_without_output_counts_as_missed() -> None:
    output = [r for r in _matching_output() if r.material != "glass jar"]

    report = score_extraction(_set(_FIVE_RULES), output)

    assert report.missed_ids == ("glass-jar",)
    assert (report.found.count, report.found.total) == (4, 5)
    assert report.invented == ()
    assert report.clears_bar is False


def test_found_share_at_the_bar_clears_it() -> None:
    extra = tuple(
        _expected(f"jar-{n}", f"jar {n}", "Glass jars") for n in range(15)
    )
    output = [
        *_matching_output(),
        *(_output(f"jar {n}", "Glass jars") for n in range(12)),
    ]

    report = score_extraction(_set(_FIVE_RULES + extra), output)

    assert (report.found.count, report.found.total) == (17, 20)
    assert report.clears_bar is True


# -- a wrong field -------------------------------------------------------------


def test_wrong_disposition_is_one_wrong_field() -> None:
    output = _matching_output()
    output[3] = _output(
        "plastic bag",
        "Plastic bags are not accepted.",
        accepted_status="rejected",
        disposition="recycling",
    )

    report = score_extraction(_set(_FIVE_RULES), output)

    assert report.wrong_fields == ("plastic-bag: disposition",)
    assert (report.fields_right.count, report.fields_right.total) == (24, 25)
    assert report.clears_bar is True


def test_wrong_status_is_one_wrong_field() -> None:
    output = [_output("plastic bag", "Plastic bags", disposition="trash")]

    report = score_extraction(_set((_BAG,)), output)

    assert report.wrong_fields == ("plastic-bag: accepted status",)


def test_fields_right_below_the_bar_fails_it() -> None:
    output = [
        _output("aluminum can", "Aluminum beverage cans", disposition="trash")
    ]

    report = score_extraction(_set((_ALUMINUM,)), output)

    assert (report.fields_right.count, report.fields_right.total) == (4, 5)
    assert report.clears_bar is False


def test_missing_preparation_step_is_a_wrong_field() -> None:
    output = [_output("glass jar", "Glass jars")]

    report = score_extraction(_set((_JAR,)), output)

    assert report.wrong_fields == ("glass-jar: preparation steps",)


def test_unscored_preparation_leaves_reworded_steps_out_of_fields_right() -> (
    None
):
    output = [
        _output("glass jar", "Glass jars", preparation=("Take the lid off",))
    ]

    report = score_extraction(_set((_JAR,)), output, score_preparation=False)

    assert report.wrong_fields == ()
    assert (report.fields_right.count, report.fields_right.total) == (4, 4)
    assert report.preparation_scored is False
    assert report.clears_bar


def test_unscored_preparation_still_counts_status_and_disposition() -> None:
    output = [_output("glass jar", "Glass jars", disposition="trash")]

    report = score_extraction(_set((_JAR,)), output, score_preparation=False)

    assert report.wrong_fields == ("glass-jar: disposition",)
    assert (report.fields_right.count, report.fields_right.total) == (3, 4)


def test_report_text_says_when_preparation_is_unscored() -> None:
    output = [_output("glass jar", "Glass jars")]

    scored = format_report(score_extraction(_set((_JAR,)), output))
    unscored = format_report(
        score_extraction(_set((_JAR,)), output, score_preparation=False)
    )

    assert "Preparation steps: unscored" not in scored
    assert "Preparation steps: unscored until anchoring (Story 3)" in unscored


def test_extra_preparation_step_is_a_wrong_field() -> None:
    output = [
        _output("glass jar", "Glass jars", preparation=("Remove lids", "Rinse"))
    ]

    report = score_extraction(_set((_JAR,)), output)

    assert report.wrong_fields == ("glass-jar: preparation steps",)


def test_step_quote_not_within_the_output_step_is_a_wrong_field() -> None:
    output = [_output("glass jar", "Glass jars", preparation=("Remove",))]

    report = score_extraction(_set((_JAR,)), output)

    assert report.wrong_fields == ("glass-jar: preparation steps",)


def test_a_steps_last_full_stop_and_case_do_not_count() -> None:
    expected = replace(_JAR, preparation=("Remove lids and caps.",))
    output = [
        _output(
            "glass jar", "Glass jars", preparation=("remove lids and caps",)
        )
    ]

    assert score_extraction(_set((expected,)), output).wrong_fields == ()


def test_step_quote_within_a_longer_output_step_is_right() -> None:
    output = [
        _output(
            "glass jar",
            "Glass jars",
            preparation=("Remove  lids and caps first",),
        )
    ]

    report = score_extraction(_set((_JAR,)), output)

    assert report.wrong_fields == ()


def test_invented_rule_fields_are_not_counted() -> None:
    output = [
        _output("aluminum can", "Aluminum beverage cans"),
        _output("aerosol can", "Glass jars", disposition="trash"),
    ]

    report = score_extraction(_set((_ALUMINUM,)), output)

    assert (report.fields_right.count, report.fields_right.total) == (5, 5)


# -- expected rules sharing a source and material ------------------------------

_CLEAN_BAG = _expected(
    "clean-plastic-bag",
    "plastic bag",
    "All items should be empty",
    preparation=("free of food residue",),
)
_TWO_BAGS = (_BAG, _CLEAN_BAG)


def _two_bags_output() -> list[ExtractedRule]:
    return [
        _output(
            "plastic bag",
            "Plastic bags are not accepted.",
            accepted_status="rejected",
            disposition="trash",
        ),
        _output(
            "Plastic Bag",
            "All items should be empty",
            preparation=("free of food residue.",),
        ),
    ]


@pytest.mark.parametrize("reverse", [False, True])
def test_rules_on_one_material_pair_by_fields_in_either_order(
    reverse: bool,
) -> None:
    output = _two_bags_output()
    if reverse:
        output.reverse()

    report = score_extraction(_set(_TWO_BAGS), output)

    assert report.invented == ()
    assert report.missed_ids == ()
    assert report.wrong_fields == ()
    assert (report.fields_right.count, report.fields_right.total) == (10, 10)


def test_report_does_not_depend_on_output_order() -> None:
    output = [
        *_two_bags_output(),
        _output("aluminum can", "Aluminum beverage cans", disposition="trash"),
        _output("glass jar", "Glass jars"),
    ]
    expected = (_ALUMINUM, _CLEAN_BAG, _JAR, _BAG)

    in_order = score_extraction(_set(expected), output)
    reversed_order = score_extraction(_set(expected), output[::-1])

    assert in_order.wrong_fields == (
        "aluminum-can: disposition",
        "glass-jar: preparation steps",
    )
    assert format_report(reversed_order) == format_report(in_order)


def test_tied_pairings_report_the_same_in_either_order() -> None:
    kept = _expected("bag-kept", "plastic bag", "Plastic bags are not accepted")
    binned = replace(
        kept, id="bag-binned", accepted_status="rejected", disposition="trash"
    )
    output = [
        _output(
            "plastic bag", "Plastic bags are not accepted", disposition="trash"
        ),
        _output(
            "plastic bag",
            "Plastic bags are not accepted",
            accepted_status="rejected",
        ),
    ]

    in_order = score_extraction(_set((kept, binned)), output)
    reversed_order = score_extraction(_set((kept, binned)), output[::-1])

    assert len(in_order.wrong_fields) == 2
    assert reversed_order.wrong_fields == in_order.wrong_fields
    assert format_report(reversed_order) == format_report(in_order)


def test_invented_and_unanchored_rules_list_in_either_order() -> None:
    output = [
        _output("aluminum can", "Aluminum beverage cans"),
        _output("cup", "Paper cups"),
        _output("lid", "Plastic lids"),
        _output("straw", None),
    ]

    in_order = score_extraction(_set((_ALUMINUM,)), output)
    reversed_order = score_extraction(_set((_ALUMINUM,)), output[::-1])

    assert len(in_order.invented) == 3
    assert len(in_order.unanchored) == 3
    assert format_report(reversed_order) == format_report(in_order)


def test_rule_pairs_only_with_a_line_its_quote_overlaps() -> None:
    first = _expected("bag-first", "plastic bag", "Plastic bags")
    second = _expected("bag-second", "plastic bag", "Glass jars")
    output = [_output("plastic bag", "Glass jars.")]

    report = score_extraction(_set((first, second)), output)

    assert report.missed_ids == ("bag-first",)


@pytest.mark.parametrize("reverse", [False, True])
def test_equal_fields_pair_by_the_longest_overlap(reverse: bool) -> None:
    short = _expected("jar-short", "glass jar", "Glass jars")
    long = _expected("jar-long", "glass jar", "Glass jars. Remove lids")
    expected = (long, short) if reverse else (short, long)
    output = [_output("glass jar", "Glass jars. Remove lids.")]

    report = score_extraction(_set(expected), output)

    assert report.missed_ids == ("jar-short",)


@pytest.mark.parametrize("reverse", [False, True])
def test_pairing_makes_the_most_pairs_before_the_most_fields(
    reverse: bool,
) -> None:
    jar = _expected("jar", "glass jar", "Glass jars")
    lid = _expected("lid", "jar lid", "Remove lids")
    output = [
        _output("glass jar", "Glass jars. Remove lids"),
        _output("glass jar", "Glass jars"),
    ]
    if reverse:
        output.reverse()

    report = score_extraction(_set((jar, lid)), output)

    assert report.invented == ()
    assert report.missed_ids == ()
    assert report.wrong_fields == ("lid: material",)


# -- D43: a qualifier tells lines on one material apart -----------------------

_SMALL_JUG = replace(
    _expected("jug-small", "plastic jug", "Glass jars"),
    qualifier="up to 5 gallons",
)
_BIG_JUG = replace(
    _expected(
        "jug-big",
        "plastic jug",
        "Glass jars",
        accepted_status="rejected",
        disposition="trash",
    ),
    qualifier="over 5 gallons",
)


def test_rule_matches_the_expected_rule_with_its_qualifier() -> None:
    output = [
        replace(
            _output(
                "plastic jug",
                "Glass jars",
                accepted_status="rejected",
                disposition="trash",
            ),
            qualifier="Over 5 Gallons",
        )
    ]

    report = score_extraction(_set((_SMALL_JUG, _BIG_JUG)), output)

    assert report.invented == ()
    assert report.missed_ids == ("jug-small",)
    assert report.wrong_fields == ()


def test_another_qualifier_is_one_wrong_field() -> None:
    output = [
        replace(_output("plastic jug", "Glass jars"), qualifier="any size")
    ]

    report = score_extraction(_set((_SMALL_JUG,)), output)

    assert report.invented == ()
    assert report.missed_ids == ()
    assert report.wrong_fields == ("jug-small: qualifier",)


def test_a_missing_qualifier_on_a_qualified_rule_is_one_wrong_field() -> None:
    output = [_output("plastic jug", "Glass jars")]

    report = score_extraction(_set((_SMALL_JUG,)), output)

    assert report.invented == ()
    assert report.wrong_fields == ("jug-small: qualifier",)


def test_qualifier_matches_case_folded_and_normalized() -> None:
    output = [
        replace(
            _output("plastic jug", "Glass jars"), qualifier="Up to  5 GALLONS"
        )
    ]

    report = score_extraction(_set((_SMALL_JUG,)), output)

    assert report.wrong_fields == ()


def test_blank_qualifier_matches_a_rule_without_one() -> None:
    output = [
        replace(
            _output("aluminum can", "Aluminum beverage cans"), qualifier="  "
        )
    ]

    report = score_extraction(_set((_ALUMINUM,)), output)

    assert report.invented == ()
    assert report.missed_ids == ()
    assert report.wrong_fields == ()


def test_report_names_an_invented_rule_with_its_qualifier() -> None:
    output = [
        replace(_output("plastic jug", "Remove lids"), qualifier="any size")
    ]

    text = format_report(score_extraction(_set((_SMALL_JUG,)), output))

    assert "plastic jug, any size" in text.splitlines()[0]


# -- TR-01: an unanchored quote ------------------------------------------------


def test_quote_not_in_its_source_counts_as_unanchored() -> None:
    output = _matching_output()
    output[0] = _output("aluminum can", "Aluminum beverage cans and foil")

    report = score_extraction(_set(_FIVE_RULES), output)

    assert [r.material for r in report.unanchored] == ["aluminum can"]
    assert (report.anchored.count, report.anchored.total) == (4, 5)
    assert report.missed_ids == ()
    assert report.clears_bar is False


def test_rule_without_a_quote_counts_as_unanchored() -> None:
    report = score_extraction(
        _set((_ALUMINUM,)), [_output("aluminum can", None)]
    )

    assert [r.material for r in report.unanchored] == ["aluminum can"]


def test_quote_from_the_other_source_counts_as_unanchored() -> None:
    output = [_output("aluminum can", "Aluminum beverage cans", source=_FAQ)]

    report = score_extraction(_set((_ALUMINUM,)), output)

    assert len(report.unanchored) == 1


def test_quote_from_an_unlisted_source_counts_as_unanchored() -> None:
    output = [
        _output(
            "aluminum can",
            "Aluminum beverage cans",
            source="https://example.gov/unlisted",
        )
    ]

    report = score_extraction(_set((_ALUMINUM,)), output)

    assert len(report.unanchored) == 1


def test_quote_differing_only_in_whitespace_and_quotes_is_anchored() -> None:
    output = [_output("aluminum can", "Aluminum\n beverage   cans")]

    report = score_extraction(_set((_ALUMINUM,)), output)

    assert report.unanchored == ()


# -- aliases, beside the bar ---------------------------------------------------


def _alias(
    alias_id: str,
    alias: str,
    material: str,
    case_type: str = "alias_denver_line",
    children: tuple[str, ...] = (),
) -> ExpectedAlias:
    return ExpectedAlias(
        id=alias_id,
        source=_PAGE,
        case_type=case_type,
        verified=True,
        alias=alias,
        material=material,
        children=children,
    )


_TIN = _alias("tin-can", "tin can", "steel can")
_SOUP = _alias(
    "soup-can",
    "soup can",
    "metal can",
    case_type="alias_parent",
    children=("aluminum can", "steel can"),
)


def test_alias_results_are_reported_and_never_change_the_bar() -> None:
    report = score_extraction(
        _set(_FIVE_RULES, aliases=(_TIN, _SOUP)),
        _matching_output(),
        [ExtractedAlias(source=_PAGE, alias="Tin Can", material="steel can")],
    )

    assert report.aliases_found_ids == ("tin-can",)
    assert report.aliases_missed_ids == ("soup-can",)
    assert report.clears_bar is True


def test_parent_alias_needs_its_children() -> None:
    wrong_children = ExtractedAlias(
        source=_PAGE,
        alias="soup can",
        material="metal can",
        children=("aluminum can",),
    )
    right_children = ExtractedAlias(
        source=_PAGE,
        alias="soup can",
        material="metal can",
        children=("Steel Can", "aluminum can"),
    )

    missed = score_extraction(_set((), aliases=(_SOUP,)), [], [wrong_children])
    found = score_extraction(_set((), aliases=(_SOUP,)), [], [right_children])

    assert missed.aliases_missed_ids == ("soup-can",)
    assert found.aliases_found_ids == ("soup-can",)


def test_alias_on_another_material_is_missed() -> None:
    report = score_extraction(
        _set((), aliases=(_TIN,)),
        [],
        [ExtractedAlias(source=_PAGE, alias="tin can", material="tin")],
    )

    assert report.aliases_missed_ids == ("tin-can",)


def test_wrong_steps_fail_the_bar_however_many_rules_have_none() -> None:
    stepless = [
        replace(_JAR, id=f"r{n}", quote=f"Item {n}", preparation=())
        for n in range(30)
    ]
    output = [_output("glass jar", f"Item {n}") for n in range(30)]
    output.append(_output("glass jar", "Glass jars", preparation=("Rinse",)))

    report = score_extraction(_set((_JAR, *stepless)), output)

    assert report.fields_right.reaches(0.9)
    assert (report.steps_right.count, report.steps_right.total) == (0, 1)
    assert not report.clears_bar


# -- AC-13, AC-15: the report --------------------------------------------------


def test_report_text_states_each_measure_and_the_verdict() -> None:
    output = _matching_output()
    output[0] = _output("aluminum can", "Aluminum beverage cans and foil")
    output[3] = _output(
        "plastic bag",
        "Plastic bags are not accepted.",
        accepted_status="rejected",
        disposition="recycling",
    )
    del output[2]
    output.append(_output("aerosol can", "Remove lids"))

    text = format_report(
        score_extraction(_set(_FIVE_RULES, aliases=(_TIN,)), output)
    )

    assert "Invented rules: 1 (needs 0): aerosol can (" + _PAGE + ")" in text
    assert "Missed rules: glass-jar" in text
    assert "Found: 80% (4/5), needs 85%" in text
    assert "Anchored: 80% (4/5), needs 100%" in text
    assert "Unanchored: aluminum can (" + _PAGE + ")" in text
    assert "Fields right: 95% (19/20), needs 90%" in text
    assert "Wrong fields: plastic-bag: disposition" in text
    assert "Aliases (beside the bar): 0 found, 1 missed: tin-can" in text
    assert text.splitlines()[-1] == "Bar: FAIL"


def test_report_text_for_a_clean_run_says_pass() -> None:
    report = score_extraction(_set(_FIVE_RULES), _matching_output())

    text = format_report(report)

    assert "Invented rules: 0 (needs 0): none" in text
    assert "Missed rules: none" in text
    assert text.splitlines()[-1] == "Bar: PASS"


def test_report_text_shows_n_a_for_a_share_with_no_cases() -> None:
    text = format_report(score_extraction(_set(()), []))

    assert "Anchored: n/a (0/0), needs 100%" in text
    assert text.splitlines()[-1] == "Bar: FAIL"


# -- Task 1.4: reference runs --------------------------------------------------


def _reference_set() -> ExtractionSet:
    return _set(_FIVE_RULES, aliases=(_TIN, _SOUP))


def test_expected_rules_rendered_as_output_clear_the_bar() -> None:
    rules, aliases = render_expected_output(_reference_set())

    report = score_extraction(_reference_set(), rules, aliases)

    assert report.invented == ()
    assert report.missed_ids == ()
    assert report.unanchored == ()
    assert report.wrong_fields == ()
    assert report.aliases_missed_ids == ()
    assert report.clears_bar is True


def test_empty_output_fails_the_bar_with_every_rule_missed() -> None:
    report = score_extraction(_reference_set(), [])

    assert report.missed_ids == (
        "aluminum-can",
        "steel-can",
        "glass-jar",
        "plastic-bag",
        "pizza-box",
    )
    assert (report.found.count, report.found.total) == (0, 5)
    assert report.aliases_missed_ids == ("tin-can", "soup-can")
    assert report.clears_bar is False


def test_rendered_rule_keeps_its_qualifier() -> None:
    rules, _ = render_expected_output(_set((_SMALL_JUG,)))

    assert rules[0].qualifier == "up to 5 gallons"


def test_real_set_rendered_as_output_clears_the_bar() -> None:
    real_set = load_extraction_set()
    rules, aliases = render_expected_output(real_set)

    report = score_extraction(real_set, rules, aliases)

    assert report.invented == ()
    assert report.missed_ids == ()
    assert report.unanchored == ()
    assert report.wrong_fields == ()
    assert report.aliases_missed_ids == ()
    assert report.clears_bar is True


def test_empty_output_fails_the_bar_on_the_real_set() -> None:
    real_set = load_extraction_set()

    report = score_extraction(real_set, [])

    assert report.missed_ids == tuple(rule.id for rule in real_set.rules)
    assert (report.found.count, report.found.total) == (
        0,
        len(real_set.rules),
    )
    assert report.clears_bar is False


def test_expected_rule_without_a_material_cannot_render() -> None:
    broken = replace(
        _expected("broken", "glass jar", "Glass jars"), material=None
    )

    with pytest.raises(ValueError, match="broken"):
        render_expected_output(_set((broken,)))


def test_rendered_rule_keeps_a_missing_disposition_as_missing() -> None:
    no_disposition = replace(_BAG, disposition=None)

    rules, _ = render_expected_output(_set((no_disposition,)))
    report = score_extraction(_set((no_disposition,)), rules)

    assert rules[0].disposition is None
    assert report.wrong_fields == ()


# -- calibration (AC-46) -------------------------------------------------------


def _read(choice: str, probability: float) -> JevRead:
    answer = JevAnswer(choice, probability, {choice: probability})
    return JevRead(
        model="jev-1.13.0",
        answers={"same_meaning": answer, "disposition": answer},
    )


def _judged(
    rule: ExtractedRule, ratio: float, read: JevRead | None
) -> JudgedRule:
    return JudgedRule(rule=rule, anchor_ratio=ratio, read=read)


def _calibration_run() -> list[JudgedRule]:
    """Two right rules, one wrong one, one invented, one unanchored."""
    return [
        _judged(
            _output("aluminum can", "Aluminum beverage cans"),
            0.9,
            _read("yes", 0.9),
        ),
        _judged(
            _output("glass jar", "Glass jars", preparation=("Remove lids",)),
            0.72,
            _read("yes", 0.85),
        ),
        _judged(
            _output(
                "plastic bag",
                "Plastic bags are not accepted",
                accepted_status="accepted",
                disposition="trash",
            ),
            0.8,
            _read("yes", 0.8),
        ),
        _judged(_output("lithium battery", None), 0.55, None),
    ]


def test_calibration_names_the_threshold_that_best_matches_the_owner() -> None:
    calibration = calibrate(_set((_ALUMINUM, _JAR, _BAG)), _calibration_run())

    assert calibration.threshold == 0.81
    assert calibration.agreement.count == 3
    assert calibration.agreement.total == 3


def test_a_no_is_a_rejection_whatever_its_probability() -> None:
    judged = [
        _judged(
            _output("aluminum can", "Aluminum beverage cans"),
            0.9,
            _read("no", 0.99),
        ),
    ]

    calibration = calibrate(_set((_ALUMINUM,)), judged)

    assert calibration.agreement.count == 0
    assert calibration.agreement.total == 1
    assert calibration.threshold == 0.75


def test_calibration_names_the_lowest_cut_off_parting_the_invented() -> None:
    calibration = calibrate(_set((_ALUMINUM, _JAR, _BAG)), _calibration_run())

    assert calibration.lowest_expected_ratio == 0.72
    assert calibration.highest_invented_ratio == 0.55
    assert calibration.anchor_min_ratio == 0.56


def test_no_cut_off_is_named_when_an_invented_rule_scores_higher() -> None:
    judged = [
        _judged(
            _output("aluminum can", "Aluminum beverage cans"),
            0.7,
            _read("yes", 0.9),
        ),
        _judged(_output("lithium battery", "Glass jars"), 0.8, None),
    ]

    calibration = calibrate(_set((_ALUMINUM,)), judged)

    assert calibration.anchor_min_ratio is None


def test_table_agreement_counts_only_state_table_cases() -> None:
    table_jar = replace(_JAR, case_types=("state_table",))

    calibration = calibrate(
        _set((_ALUMINUM, table_jar, _BAG)), _calibration_run()
    )

    assert calibration.table_agreement.count == 1
    assert calibration.table_agreement.total == 1


def test_calibration_report_names_both_values() -> None:
    calibration = calibrate(_set((_ALUMINUM, _JAR, _BAG)), _calibration_run())

    report = format_calibration(calibration)

    assert "Jev threshold: 0.81 (agrees on 3/3 rules)" in report
    assert "Jev on table cases: n/a (0/0)" in report
    assert "Anchor cut-off: 0.56" in report
    assert "lowest expected 0.72, highest invented 0.55" in report
