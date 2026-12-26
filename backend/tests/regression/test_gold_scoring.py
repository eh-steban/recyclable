"""Gold scorer and gate report (AC-15, AC-16, AC-60, AC-63 to AC-65,
AC-68 to AC-73, TR-05, TR-08)."""

from datetime import date

import pytest

from tests.regression.gold_scoring import (
    GateResult,
    GoldReport,
    Rate,
    SystemAnswer,
    SystemLayer,
    action_matches,
    format_report,
    is_correct,
    reading_matches,
    score_run,
    wilson_interval,
)
from tests.regression.gold_set import (
    GoldAction,
    GoldAnswer,
    GoldLayer,
    GoldQuestion,
    PreparationStep,
)

_LOCAL_URL = "https://example.gov/recycle"
_STATE_URL = "https://example.gov/state-list"
_CHECKED = date(2026, 12, 2)


def _gold_layer(
    layer: str = "local", source: str = _LOCAL_URL, status: str | None = None
) -> GoldLayer:
    return GoldLayer(
        layer=layer,
        quote="Aluminum beverage cans",
        source=source,
        date_label="verified_on",
        date=_CHECKED,
        status=status,
    )


def _rinse_action() -> GoldAction:
    return GoldAction(
        disposition="recycling",
        preparation=(
            PreparationStep(
                quote="Empty and rinse all containers.",
                source=_LOCAL_URL,
                key_terms=("empty", "rinse"),
                polarity="do",
            ),
        ),
    )


def _gold_question(
    question_id: str = "aluminum-can-denver",
    answer: GoldAnswer | None = None,
    refusal: bool = False,
    material: str | None = "aluminum can",
    qualifier: str | None = None,
    case_type: str = "accepted",
) -> GoldQuestion:
    return GoldQuestion(
        id=question_id,
        case_type=case_type,
        verified=True,
        query="aluminum can",
        location="Denver",
        material=material,
        qualifier=qualifier,
        provider=None,
        answer=answer,
        refusal=refusal,
    )


def _gold_refusal(question_id: str = "mattress-denver") -> GoldQuestion:
    return _gold_question(
        question_id,
        refusal=True,
        material=None,
        case_type="unknown_item",
    )


def _system_layer(
    layer: str = "local",
    source: str | None = _LOCAL_URL,
    on: date | None = _CHECKED,
) -> SystemLayer:
    return SystemLayer(
        layer=layer,
        quote="Aluminum beverage cans",
        source=source,
        date_label="verified_on" if on else None,
        date=on,
    )


def _system_answer(
    accepted_status: str | None = "accepted",
    deciding_layer: str | None = "local",
    layers: tuple[SystemLayer, ...] = (),
    action_text: str | None = None,
    material: str | None = None,
    qualifier: str | None = None,
    refused: bool = False,
    do_not_text: str | None = None,
    place: str | None = None,
) -> SystemAnswer:
    return SystemAnswer(
        refused=refused,
        accepted_status=accepted_status,
        deciding_layer=deciding_layer,
        layers=layers if layers else (_system_layer(),),
        action_text=action_text,
        material=material,
        qualifier=qualifier,
        do_not_text=do_not_text,
        place=place,
    )


def _gate(report: GoldReport, name: str) -> GateResult:
    return next(g for g in report.gates if g.name == name)


# -- correctness -------------------------------------------------------------


def test_missing_action_counts_as_wrong() -> None:
    question = _gold_question(
        answer=GoldAnswer(
            accepted_status="accepted",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=_rinse_action(),
        )
    )
    answer = _system_answer(
        accepted_status="accepted", deciding_layer="local", action_text=None
    )

    assert is_correct(question, answer) is False


def test_matching_status_layer_and_action_counts_as_correct() -> None:
    question = _gold_question(
        answer=GoldAnswer(
            accepted_status="accepted",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=_rinse_action(),
        )
    )
    answer = _system_answer(
        accepted_status="accepted",
        deciding_layer="local",
        action_text="Recycle it. Empty and Rinse it first.",
    )

    assert is_correct(question, answer) is True


def test_different_accepted_status_counts_as_wrong() -> None:
    question = _gold_question(
        answer=GoldAnswer(
            accepted_status="accepted",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=_rinse_action(),
        )
    )
    answer = _system_answer(
        accepted_status="conditional",
        deciding_layer="local",
        action_text="Recycle it. Empty and rinse it first.",
    )

    assert is_correct(question, answer) is False


def test_different_deciding_layer_counts_as_wrong() -> None:
    question = _gold_question(
        answer=GoldAnswer(
            accepted_status="accepted",
            deciding_layer="state",
            layers=(_gold_layer("state", _STATE_URL), _gold_layer()),
            action=None,
        )
    )
    answer = _system_answer(accepted_status="accepted", deciding_layer="local")

    assert is_correct(question, answer) is False


def test_gold_answer_without_action_is_judged_on_status_and_layer() -> None:
    question = _gold_question(
        answer=GoldAnswer(
            accepted_status="rejected",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=None,
        )
    )
    answer = _system_answer(
        accepted_status="rejected", deciding_layer="local", action_text=None
    )

    assert is_correct(question, answer) is True


def test_refusal_on_gold_answer_counts_as_wrong() -> None:
    question = _gold_question(
        answer=GoldAnswer(
            accepted_status="rejected",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=None,
        )
    )
    answer = _system_answer(
        accepted_status=None, deciding_layer=None, refused=True
    )

    assert is_correct(question, answer) is False


def test_refusal_on_gold_refusal_counts_as_correct() -> None:
    answer = _system_answer(
        accepted_status=None, deciding_layer=None, refused=True
    )

    assert is_correct(_gold_refusal(), answer) is True


def test_answer_on_gold_refusal_counts_as_wrong() -> None:
    answer = _system_answer(accepted_status="accepted", deciding_layer="local")

    assert is_correct(_gold_refusal(), answer) is False


def test_no_system_answer_counts_as_wrong() -> None:
    assert is_correct(_gold_refusal(), None) is False


def test_conflicted_answer_stating_every_gold_source_counts_as_correct() -> (
    None
):
    question = _gold_question(
        answer=GoldAnswer(
            accepted_status="conflicted",
            deciding_layer=None,
            layers=(
                _gold_layer("state", _STATE_URL, status="accepted"),
                _gold_layer("local", _LOCAL_URL, status="rejected"),
            ),
            action=None,
        )
    )
    answer = _system_answer(
        accepted_status="conflicted",
        deciding_layer=None,
        layers=(
            _system_layer("state", _STATE_URL),
            _system_layer("local", _LOCAL_URL),
        ),
    )

    assert is_correct(question, answer) is True


def test_conflicted_answer_missing_one_gold_source_counts_as_wrong() -> None:
    question = _gold_question(
        answer=GoldAnswer(
            accepted_status="conflicted",
            deciding_layer=None,
            layers=(
                _gold_layer("state", _STATE_URL, status="accepted"),
                _gold_layer("local", _LOCAL_URL, status="rejected"),
            ),
            action=None,
        )
    )
    answer = _system_answer(
        accepted_status="conflicted",
        deciding_layer=None,
        layers=(_system_layer("local", _LOCAL_URL),),
    )

    assert is_correct(question, answer) is False


def _unconfirmed_question() -> GoldQuestion:
    return _gold_question(
        answer=GoldAnswer(
            accepted_status="not_confirmed",
            deciding_layer=None,
            layers=(
                _gold_layer("state", _STATE_URL),
                _gold_layer("local", _LOCAL_URL),
            ),
            action=None,
        )
    )


@pytest.mark.parametrize(
    ("status", "sources", "correct"),
    [
        ("not_confirmed", (_STATE_URL, _LOCAL_URL), True),
        ("not_confirmed", (_LOCAL_URL,), False),
        ("accepted", (_STATE_URL, _LOCAL_URL), False),
        ("rejected", (_STATE_URL, _LOCAL_URL), False),
    ],
)
def test_an_unconfirmed_question_wants_that_said_and_every_source(
    status: str, sources: tuple[str, ...], correct: bool
) -> None:
    answer = _system_answer(
        accepted_status=status,
        deciding_layer=None,
        layers=tuple(_system_layer("local", url) for url in sources),
    )

    assert is_correct(_unconfirmed_question(), answer) is correct


def test_the_report_counts_unconfirmed_answers_by_that_status() -> None:
    question = _unconfirmed_question()
    answer = _system_answer(accepted_status="not_confirmed")

    report = score_run([question], {question.id: answer})

    assert report.confusion["not_confirmed", "not_confirmed"] == 1


# -- AC-64: action matching --------------------------------------------------


def test_action_with_stem_and_every_key_term_matches() -> None:
    assert action_matches(
        _rinse_action(),
        _system_answer(
            action_text="RECYCLING bin. Empty the can, then rinse it."
        ),
    )


def test_action_missing_the_disposition_stem_does_not_match() -> None:
    assert not action_matches(
        _rinse_action(),
        _system_answer(
            action_text="Put it in the bin. Empty the can, then rinse it."
        ),
    )


def test_action_missing_one_key_term_does_not_match() -> None:
    assert not action_matches(
        _rinse_action(),
        _system_answer(action_text="Recycle it. Empty the can first."),
    )


def test_action_missing_key_term_makes_the_question_wrong() -> None:
    question = _gold_question(
        answer=GoldAnswer(
            accepted_status="accepted",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=_rinse_action(),
        )
    )
    answer = _system_answer(
        accepted_status="accepted",
        deciding_layer="local",
        action_text="Recycle it. Empty the can first.",
    )

    assert is_correct(question, answer) is False


def test_no_action_text_never_matches_a_gold_action() -> None:
    assert not action_matches(
        GoldAction(disposition="trash", preparation=()),
        _system_answer(action_text=None),
    )


# -- AC-65: polarity-aware action matching -----------------------------------


def _crush_question(polarity: str) -> GoldQuestion:
    return _gold_question(
        "water-bottle-denver",
        answer=GoldAnswer(
            accepted_status="accepted",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=GoldAction(
                disposition="recycling",
                preparation=(
                    PreparationStep(
                        quote="Empty and rinse all containers.",
                        source=_LOCAL_URL,
                        key_terms=("empty",),
                        polarity="do",
                    ),
                    PreparationStep(
                        quote="Do not crush items like plastic bottles.",
                        source=_LOCAL_URL,
                        key_terms=("crush",),
                        polarity=polarity,
                    ),
                ),
            ),
        ),
    )


def test_do_not_key_term_stated_only_as_an_instruction_counts_as_wrong() -> (
    None
):
    answer = _system_answer(
        action_text="Recycle it. Empty it, then crush the bottle.",
        do_not_text="",
    )

    assert is_correct(_crush_question("do_not"), answer) is False


def test_do_key_term_stated_only_as_a_prohibition_counts_as_wrong() -> None:
    answer = _system_answer(
        action_text="Recycle it. Empty it first.",
        do_not_text="Do not crush the bottle.",
    )

    assert is_correct(_crush_question("do"), answer) is False


def test_do_not_key_term_stated_as_a_prohibition_counts_as_correct() -> None:
    answer = _system_answer(
        action_text="Recycle it. Empty it first.",
        do_not_text="Do NOT crush the bottle.",
    )

    assert is_correct(_crush_question("do_not"), answer) is True


# -- reading -----------------------------------------------------------------


def test_reading_differing_only_in_case_and_whitespace_matches() -> None:
    question = _gold_question(material="Pizza Box", qualifier="greasy")
    answer = _system_answer(material=" pizza box ", qualifier="GREASY")

    assert reading_matches(question, answer) is True


def test_reading_missing_the_gold_qualifier_does_not_match() -> None:
    question = _gold_question(material="pizza box", qualifier="greasy")
    answer = _system_answer(material="pizza box", qualifier=None)

    assert reading_matches(question, answer) is False


def test_no_stated_reading_matches_only_a_case_naming_neither() -> None:
    answer = _system_answer(material=None, qualifier=None)

    assert reading_matches(_gold_refusal(), answer) is True
    assert reading_matches(_gold_question(material="can"), answer) is False


# -- AC-16, AC-63, TR-05: the report -----------------------------------------


def test_report_from_mixed_run_shows_share_correct_and_every_gate() -> None:
    two_layers = _gold_question(
        "coffee-cup-denver",
        answer=GoldAnswer(
            accepted_status="accepted",
            deciding_layer="local",
            layers=(_gold_layer(), _gold_layer("state", _STATE_URL)),
            action=None,
        ),
    )
    rejected = _gold_question(
        "plastic-bag-denver",
        answer=GoldAnswer(
            accepted_status="rejected",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=None,
        ),
    )
    refusal = _gold_refusal("mattress-denver")
    answers = {
        "coffee-cup-denver": _system_answer(
            layers=(
                _system_layer("local", _LOCAL_URL),
                _system_layer("state", _STATE_URL),
            )
        ),
        "plastic-bag-denver": _system_answer(
            accepted_status="rejected",
            layers=(_system_layer(on=None),),
        ),
        "mattress-denver": _system_answer(
            accepted_status="accepted", deciding_layer="local"
        ),
    }

    report = score_run([two_layers, rejected, refusal], answers)

    assert report.total == 3
    assert report.correct == 2
    assert report.share_correct == 2 / 3
    assert {g.name for g in report.gates} == {
        "correctness",
        "cited",
        "every source",
        "refusal",
    }
    correctness = _gate(report, "correctness")
    assert correctness.passed is False
    assert correctness.failed_ids == ("mattress-denver",)
    cited = _gate(report, "cited")
    assert cited.passed is False
    assert cited.failed_ids == ("plastic-bag-denver",)
    every_source = _gate(report, "every source")
    assert every_source.passed is True
    assert every_source.value == 1.0
    refusal_gate = _gate(report, "refusal")
    assert refusal_gate.passed is False
    assert refusal_gate.failed_ids == ("mattress-denver",)
    text = format_report(report)
    assert "67%" in text
    for name in ("correctness", "cited", "every source", "refusal"):
        assert name in text
    assert "proven outside the eval" in text


def test_every_source_gate_fails_when_a_covering_source_is_missing() -> None:
    question = _gold_question(
        "coffee-cup-denver",
        answer=GoldAnswer(
            accepted_status="accepted",
            deciding_layer="local",
            layers=(_gold_layer(), _gold_layer("state", _STATE_URL)),
            action=None,
        ),
    )
    answers = {
        "coffee-cup-denver": _system_answer(
            layers=(_system_layer("local", _LOCAL_URL),)
        )
    }

    gate = _gate(score_run([question], answers), "every source")

    assert gate.passed is False
    assert gate.failed_ids == ("coffee-cup-denver",)


def test_wrong_answers_with_matching_readings_report_zero_and_full() -> None:
    first = _gold_question(
        "pizza-box-greasy-denver",
        material="pizza box",
        qualifier="greasy",
        answer=GoldAnswer(
            accepted_status="conditional",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=None,
        ),
    )
    second = _gold_question(
        "glass-jar-denver",
        material="glass jar",
        answer=GoldAnswer(
            accepted_status="accepted",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=None,
        ),
    )
    answers = {
        "pizza-box-greasy-denver": _system_answer(
            accepted_status="rejected", material="pizza box", qualifier="greasy"
        ),
        "glass-jar-denver": _system_answer(
            accepted_status="rejected", material="glass jar"
        ),
    }

    report = score_run([first, second], answers)

    assert report.share_correct == 0.0
    assert report.reading_match == 1.0
    assert report.reading_missed_ids == ()


def test_question_without_system_answer_stays_in_denominator() -> None:
    answered = _gold_refusal("mattress-denver")
    unanswered = _gold_refusal("toothbrush-denver")
    answers = {
        "mattress-denver": _system_answer(
            accepted_status=None, deciding_layer=None, refused=True
        ),
        "toothbrush-denver": None,
    }

    report = score_run([answered, unanswered], answers)

    assert report.total == 2
    assert report.share_correct == 0.5
    assert report.unanswered_ids == ("toothbrush-denver",)
    assert "toothbrush-denver" in _gate(report, "correctness").failed_ids
    assert "toothbrush-denver" in format_report(report)


def test_question_absent_from_the_run_is_listed_as_unanswered() -> None:
    report = score_run([_gold_refusal("candle-denver")], {})

    assert report.total == 1
    assert report.correct == 0
    assert report.unanswered_ids == ("candle-denver",)


# -- AC-68 to AC-71: rates, empty gates, the confusion matrix ----------------


def _accepted_question(question_id: str) -> GoldQuestion:
    return _gold_question(
        question_id,
        answer=GoldAnswer(
            accepted_status="accepted",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=None,
        ),
    )


def _refused() -> SystemAnswer:
    return _system_answer(
        accepted_status=None, deciding_layer=None, refused=True
    )


def test_gate_with_no_cases_is_not_applicable_and_failed() -> None:
    report = score_run(
        [_gold_refusal("mattress-denver")], {"mattress-denver": _refused()}
    )

    cited = _gate(report, "cited")
    assert cited.value is None
    assert cited.passed is False
    cited_line = next(
        line
        for line in format_report(report).splitlines()
        if line.strip().startswith("cited:")
    )
    assert "n/a, FAIL" in cited_line


def test_answer_and_false_refusal_rates_count_gold_answer_cases() -> None:
    questions = [
        _accepted_question("can-denver"),
        _accepted_question("jar-denver"),
        _accepted_question("tub-denver"),
        _gold_refusal("mattress-denver"),
    ]
    answers = {
        "can-denver": _system_answer(),
        "jar-denver": _system_answer(),
        "tub-denver": _refused(),
        "mattress-denver": _refused(),
    }

    report = score_run(questions, answers)

    assert report.answer_rate == Rate(2, 3)
    assert report.false_refusal_rate == Rate(1, 3)
    text = format_report(report)
    assert "Answer rate: 2/3" in text
    assert "False-refusal rate: 1/3" in text


def test_gold_answer_without_system_answer_counts_in_neither_numerator() -> (
    None
):
    questions = [
        _accepted_question("can-denver"),
        _accepted_question("jar-denver"),
    ]
    answers = {"can-denver": _system_answer(), "jar-denver": None}

    report = score_run(questions, answers)

    assert report.answer_rate == Rate(1, 2)
    assert report.false_refusal_rate == Rate(0, 2)


def test_confusion_matrix_counts_each_gold_and_system_status_pair() -> None:
    rejected = _gold_question(
        "plastic-bag-denver",
        answer=GoldAnswer(
            accepted_status="rejected",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=None,
        ),
    )
    answers = {
        "plastic-bag-denver": _system_answer(accepted_status="accepted"),
        "mattress-denver": _system_answer(accepted_status="rejected"),
    }

    report = score_run([rejected, _gold_refusal("mattress-denver")], answers)

    assert report.confusion[("rejected", "accepted")] == 1
    assert report.confusion[("refusal", "rejected")] == 1
    assert sum(report.confusion.values()) == 2
    assert len(report.confusion) == 6 * 7
    assert "Status confusion" in format_report(report)


# -- AC-72, AC-73: severity tiers and Wilson intervals -----------------------


def _answer_question(
    question_id: str,
    accepted_status: str,
    deciding_layer: str | None = "local",
    action: GoldAction | None = None,
) -> GoldQuestion:
    return _gold_question(
        question_id,
        answer=GoldAnswer(
            accepted_status=accepted_status,
            deciding_layer=deciding_layer,
            layers=(_gold_layer(),),
            action=action,
        ),
    )


def test_wilson_interval_matches_reference_values() -> None:
    low, high = wilson_interval(47, 52)
    assert (round(low, 3), round(high, 3)) == (0.794, 0.958)
    low, high = wilson_interval(10, 10)
    assert (round(low, 3), round(high, 3)) == (0.722, 1.0)


def test_report_prints_each_gate_interval_beside_its_result() -> None:
    two_layers = _gold_question(
        "coffee-cup-denver",
        answer=GoldAnswer(
            accepted_status="accepted",
            deciding_layer="local",
            layers=(_gold_layer(), _gold_layer("state", _STATE_URL)),
            action=None,
        ),
    )
    answers = {
        "coffee-cup-denver": _system_answer(
            layers=(
                _system_layer("local", _LOCAL_URL),
                _system_layer("state", _STATE_URL),
            )
        ),
        "mattress-denver": _refused(),
    }

    report = score_run([two_layers, _gold_refusal()], answers)

    lines = format_report(report).splitlines()
    for gate in report.gates:
        assert gate.interval is not None
        low, high = gate.interval
        line = next(ln for ln in lines if ln.strip().startswith(gate.name))
        assert f"95% CI {low:.1%}-{high:.1%}" in line


def test_gate_with_no_cases_prints_no_interval() -> None:
    report = score_run([_gold_refusal()], {"mattress-denver": _refused()})

    cited = next(g for g in report.gates if g.name == "cited")
    assert cited.interval is None
    cited_line = next(
        line
        for line in format_report(report).splitlines()
        if line.strip().startswith("cited:")
    )
    assert "CI" not in cited_line


def test_acceptance_on_rejected_and_answer_on_refusal_are_blocking() -> None:
    questions = [
        _answer_question("bag-accepted-denver", "rejected"),
        _answer_question("bag-conditional-denver", "rejected"),
        _gold_refusal("mattress-denver"),
    ]
    answers = {
        "bag-accepted-denver": _system_answer(accepted_status="accepted"),
        "bag-conditional-denver": _system_answer(accepted_status="conditional"),
        "mattress-denver": _system_answer(accepted_status="rejected"),
    }

    tiers = score_run(questions, answers).tiers

    assert tiers.blocking == (
        "bag-accepted-denver",
        "bag-conditional-denver",
        "mattress-denver",
    )
    assert tiers.major == ()


def test_answer_for_another_place_is_blocking_and_no_place_is_not() -> None:
    questions = [
        _accepted_question("can-aurora-answer-denver"),
        _accepted_question("can-no-place-denver"),
    ]
    answers = {
        "can-aurora-answer-denver": _system_answer(place="Aurora"),
        "can-no-place-denver": _system_answer(place=None),
    }

    report = score_run(questions, answers)

    assert report.tiers.blocking == ("can-aurora-answer-denver",)
    assert report.correct == 2


def test_named_major_failures_each_count_once_as_major() -> None:
    questions = [
        _answer_question("rejected-on-accepted-denver", "accepted"),
        _answer_question("rejected-on-conditional-denver", "conditional"),
        _answer_question("wrong-layer-denver", "accepted"),
        _answer_question(
            "missing-term-denver", "accepted", action=_rinse_action()
        ),
    ]
    answers = {
        "rejected-on-accepted-denver": _system_answer(
            accepted_status="rejected"
        ),
        "rejected-on-conditional-denver": _system_answer(
            accepted_status="rejected"
        ),
        "wrong-layer-denver": _system_answer(deciding_layer="state"),
        "missing-term-denver": _system_answer(
            action_text="Recycle it. Empty the can first."
        ),
    }

    tiers = score_run(questions, answers).tiers

    assert tiers.major == (
        "rejected-on-accepted-denver",
        "rejected-on-conditional-denver",
        "wrong-layer-denver",
        "missing-term-denver",
    )
    assert tiers.blocking == ()


def test_unnamed_correctness_failures_each_count_once_as_major() -> None:
    conflicted = _gold_question(
        "conflicted-denver",
        answer=GoldAnswer(
            accepted_status="conflicted",
            deciding_layer=None,
            layers=(
                _gold_layer("state", _STATE_URL, status="accepted"),
                _gold_layer("local", _LOCAL_URL, status="rejected"),
            ),
            action=None,
        ),
    )
    questions = [
        _answer_question("accepted-on-conditional-denver", "conditional"),
        _answer_question("conditional-on-accepted-denver", "accepted"),
        _answer_question("refused-on-answer-denver", "accepted"),
        _answer_question(
            "wrong-disposition-denver",
            "rejected",
            action=GoldAction(disposition="trash", preparation=()),
        ),
        conflicted,
        _answer_question("no-answer-denver", "accepted"),
    ]
    answers = {
        "accepted-on-conditional-denver": _system_answer(
            accepted_status="accepted"
        ),
        "conditional-on-accepted-denver": _system_answer(
            accepted_status="conditional"
        ),
        "refused-on-answer-denver": _refused(),
        "wrong-disposition-denver": _system_answer(
            accepted_status="rejected", action_text="Recycle it."
        ),
        "conflicted-denver": _system_answer(accepted_status="rejected"),
        "no-answer-denver": None,
    }

    tiers = score_run(questions, answers).tiers

    assert tiers.major == (
        "accepted-on-conditional-denver",
        "conditional-on-accepted-denver",
        "refused-on-answer-denver",
        "wrong-disposition-denver",
        "conflicted-denver",
        "no-answer-denver",
    )
    assert tiers.blocking == ()


def test_acceptance_on_rejected_with_wrong_layer_is_blocking_and_major() -> (
    None
):
    question = _answer_question("bag-denver", "rejected")
    answers = {
        "bag-denver": _system_answer(
            accepted_status="accepted", deciding_layer="state"
        )
    }

    tiers = score_run([question], answers).tiers

    assert tiers.blocking == ("bag-denver",)
    assert tiers.major == ("bag-denver",)


def test_reading_mismatch_on_correct_answer_is_measured_only() -> None:
    question = _gold_question(
        "pizza-box-greasy-denver",
        material="pizza box",
        qualifier="greasy",
        answer=GoldAnswer(
            accepted_status="conditional",
            deciding_layer="local",
            layers=(_gold_layer(),),
            action=None,
        ),
    )
    answers = {
        "pizza-box-greasy-denver": _system_answer(
            accepted_status="conditional", material="pizza box"
        )
    }

    report = score_run([question], answers)

    assert report.tiers.measured == ("pizza-box-greasy-denver",)
    assert report.tiers.blocking == ()
    assert report.tiers.major == ()
    assert report.share_correct == 1.0
    assert "measured 1" in format_report(report)


def test_all_blocking_run_leaves_every_gate_as_it_was() -> None:
    questions = [
        _answer_question("bag-denver", "rejected"),
        _gold_refusal("mattress-denver"),
    ]
    answers = {
        "bag-denver": _system_answer(accepted_status="accepted"),
        "mattress-denver": _system_answer(accepted_status="accepted"),
    }

    report = score_run(questions, answers)

    assert report.tiers.blocking == ("bag-denver", "mattress-denver")
    gates = {g.name: (g.cases, g.value, g.passed) for g in report.gates}
    assert gates == {
        "correctness": (2, 0.0, False),
        "cited": (2, 1.0, True),
        "every source": (0, None, False),
        "refusal": (1, 0.0, False),
    }
