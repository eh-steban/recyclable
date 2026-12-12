"""Gold scorer and gate report (AC-15, AC-16, AC-60, AC-63, AC-64, TR-05)."""

from datetime import date

from tests.regression.gold_scoring import (
    GateResult,
    GoldReport,
    SystemAnswer,
    SystemLayer,
    action_matches,
    format_report,
    is_correct,
    reading_matches,
    score_run,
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
) -> SystemAnswer:
    return SystemAnswer(
        refused=refused,
        accepted_status=accepted_status,
        deciding_layer=deciding_layer,
        layers=layers if layers else (_system_layer(),),
        action_text=action_text,
        material=material,
        qualifier=qualifier,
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


# -- AC-64: action matching --------------------------------------------------


def test_action_with_stem_and_every_key_term_matches() -> None:
    assert action_matches(
        _rinse_action(), "RECYCLING bin. Empty the can, then rinse it."
    )


def test_action_missing_the_disposition_stem_does_not_match() -> None:
    assert not action_matches(
        _rinse_action(), "Put it in the bin. Empty the can, then rinse it."
    )


def test_action_missing_one_key_term_does_not_match() -> None:
    assert not action_matches(
        _rinse_action(), "Recycle it. Empty the can first."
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
        GoldAction(disposition="trash", preparation=()), None
    )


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
