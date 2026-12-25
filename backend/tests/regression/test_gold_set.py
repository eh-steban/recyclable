"""Gold-set loader and checks (AC-11 to AC-14, AC-61, AC-62, TR-01 to TR-05).

Each check runs on a small inline set under tmp_path, and once on the
owner-verified case files.
"""

from pathlib import Path

import pytest
import yaml

from tests.regression.gold_set import (
    CASES_DIR,
    GoldSet,
    GoldSetError,
    check_answer_or_refusal,
    check_case_types_present,
    check_gold_answers,
    check_query_and_material,
    check_question_count,
    check_quotes_in_sources,
    check_verified,
    check_verified_on_dates,
    load_gold_set,
)

_URL = "https://example.gov/recycle"
_OTHER_URL = "https://example.gov/state-list"


def _source(
    url: str = _URL,
    text: str = "Aluminum beverage cans. Rinse all containers.",
    checked_on: str = "2026-12-02",
) -> dict[str, object]:
    return {
        "url": url,
        "title": "Accepted for Recycling",
        "checked_on": checked_on,
        "text": text,
    }


def _layer(
    quote: str = "Aluminum beverage cans",
    layer: str = "local",
    source: str = _URL,
    date_label: str = "verified_on",
    date: str = "2026-12-02",
) -> dict[str, object]:
    return {
        "layer": layer,
        "quote": quote,
        "source": source,
        "date_label": date_label,
        "date": date,
    }


def _answer_case(
    case_id: str = "aluminum-can-denver",
    answer: dict[str, object] | None = None,
    **fields: object,
) -> dict[str, object]:
    case: dict[str, object] = {
        "id": case_id,
        "case_type": "accepted",
        "verified": True,
        "query": "aluminum can",
        "location": "Denver",
        "material": "aluminum can",
        "answer": answer
        if answer is not None
        else {
            "accepted_status": "accepted",
            "deciding_layer": "local",
            "layers": [_layer()],
        },
    }
    case.update(fields)
    return case


def _refusal_case(
    case_id: str = "mattress-denver", **fields: object
) -> dict[str, object]:
    case: dict[str, object] = {
        "id": case_id,
        "case_type": "unknown_item",
        "verified": True,
        "query": "mattress",
        "location": "Denver",
        "material": None,
        "refusal": True,
    }
    case.update(fields)
    return case


def _load(
    tmp_path: Path,
    questions: list[dict[str, object]],
    sources: list[dict[str, object]] | None = None,
) -> GoldSet:
    questions_path = tmp_path / "gold.yaml"
    sources_path = tmp_path / "gold-sources.yaml"
    questions_path.write_text(yaml.safe_dump({"questions": questions}))
    sources_path.write_text(
        yaml.safe_dump({"sources": sources if sources else [_source()]})
    )
    return load_gold_set(questions_path, sources_path)


@pytest.fixture(scope="module")
def real_gold_set() -> GoldSet:
    return load_gold_set()


# -- loader ----------------------------------------------------------------


def test_loader_reads_answer_and_refusal_cases(tmp_path: Path) -> None:
    gold_set = _load(
        tmp_path,
        [
            _answer_case(
                "greasy-pizza-box-denver",
                qualifier="greasy",
                provider="Republic",
                review_note="the owner's reasoning",
                answer={
                    "accepted_status": "conditional",
                    "deciding_layer": "local",
                    "layers": [_layer()],
                    "action": {
                        "disposition": "recycling",
                        "preparation": [
                            {
                                "quote": "Rinse all containers.",
                                "source": _URL,
                                "key_terms": ["rinse"],
                                "polarity": "do",
                            }
                        ],
                    },
                },
            ),
            _refusal_case("mattress-denver"),
        ],
    )

    answered, refused = gold_set.questions
    assert answered.id == "greasy-pizza-box-denver"
    assert answered.qualifier == "greasy"
    assert answered.provider == "Republic"
    assert answered.refusal is False
    assert answered.answer is not None
    assert answered.answer.accepted_status == "conditional"
    assert answered.answer.layers[0].quote == "Aluminum beverage cans"
    assert answered.answer.layers[0].date is not None
    assert answered.answer.layers[0].date.isoformat() == "2026-12-02"
    assert answered.answer.action is not None
    assert answered.answer.action.disposition == "recycling"
    assert answered.answer.action.preparation[0].key_terms == ("rinse",)
    assert answered.answer.action.preparation[0].polarity == "do"
    assert refused.id == "mattress-denver"
    assert refused.refusal is True
    assert refused.answer is None
    assert refused.material is None
    assert gold_set.source(_URL) is not None


def test_layer_source_absent_from_sources_file_names_question_id(
    tmp_path: Path,
) -> None:
    case = _answer_case(
        "orphan-source-denver",
        answer={
            "accepted_status": "accepted",
            "deciding_layer": "local",
            "layers": [_layer(source="https://example.gov/not-listed")],
        },
    )

    with pytest.raises(GoldSetError, match="orphan-source-denver"):
        _load(tmp_path, [case])


def test_preparation_source_absent_from_sources_file_names_question_id(
    tmp_path: Path,
) -> None:
    case = _answer_case(
        "orphan-step-denver",
        answer={
            "accepted_status": "accepted",
            "deciding_layer": "local",
            "layers": [_layer()],
            "action": {
                "disposition": "recycling",
                "preparation": [
                    {
                        "quote": "Rinse all containers.",
                        "source": "https://example.gov/not-listed",
                        "key_terms": ["rinse"],
                    }
                ],
            },
        },
    )

    with pytest.raises(GoldSetError, match="orphan-step-denver"):
        _load(tmp_path, [case])


def test_duplicate_question_id_names_the_id(tmp_path: Path) -> None:
    with pytest.raises(GoldSetError, match="twice-denver"):
        _load(
            tmp_path,
            [_answer_case("twice-denver"), _refusal_case("twice-denver")],
        )


def test_answer_that_is_not_a_mapping_names_question_id(
    tmp_path: Path,
) -> None:
    case = _answer_case("list-answer-denver")
    case["answer"] = ["accepted"]

    with pytest.raises(GoldSetError, match="list-answer-denver"):
        _load(tmp_path, [case])


def test_item_in_place_of_query_names_question_id(tmp_path: Path) -> None:
    case = _answer_case("item-key-denver")
    del case["query"]
    case["item"] = "aluminum can"

    with pytest.raises(GoldSetError, match="item-key-denver"):
        _load(tmp_path, [case])


def test_unknown_case_type_names_question_id(tmp_path: Path) -> None:
    case = _answer_case("odd-type-denver", case_type="trick_question")

    with pytest.raises(GoldSetError, match="odd-type-denver"):
        _load(tmp_path, [case])


# -- AC-11: size and answer-or-refusal ---------------------------------------


def test_fewer_than_fifty_questions_is_a_violation(tmp_path: Path) -> None:
    questions = [_answer_case(f"case-{n}") for n in range(49)]

    violations = check_question_count(_load(tmp_path, questions))

    assert len(violations) == 1
    assert "49" in violations[0]


def test_fifty_questions_pass_the_count(tmp_path: Path) -> None:
    questions = [_answer_case(f"case-{n}") for n in range(50)]

    assert check_question_count(_load(tmp_path, questions)) == []


def test_question_with_both_answer_and_refusal_names_question_id(
    tmp_path: Path,
) -> None:
    gold_set = _load(
        tmp_path,
        [_answer_case("both-denver", refusal=True), _refusal_case()],
    )

    violations = check_answer_or_refusal(gold_set)

    assert len(violations) == 1
    assert "both-denver" in violations[0]


def test_question_with_neither_answer_nor_refusal_names_question_id(
    tmp_path: Path,
) -> None:
    case = _refusal_case("neither-denver")
    del case["refusal"]

    violations = check_answer_or_refusal(_load(tmp_path, [case]))

    assert len(violations) == 1
    assert "neither-denver" in violations[0]


def test_real_gold_set_holds_fifty_answer_or_refusal_questions(
    real_gold_set: GoldSet,
) -> None:
    assert check_question_count(real_gold_set) == []
    assert check_answer_or_refusal(real_gold_set) == []


# -- AC-12: a gold answer is complete ----------------------------------------


def test_complete_gold_answer_has_no_violation(tmp_path: Path) -> None:
    gold_set = _load(tmp_path, [_answer_case("complete-denver")])

    assert check_gold_answers(gold_set) == []


def test_deciding_layer_not_among_listed_layers_names_question_id(
    tmp_path: Path,
) -> None:
    case = _answer_case(
        "state-decides-denver",
        answer={
            "accepted_status": "accepted",
            "deciding_layer": "state",
            "layers": [_layer(layer="local")],
        },
    )

    violations = check_gold_answers(_load(tmp_path, [case]))

    assert len(violations) == 1
    assert "state-decides-denver" in violations[0]


def test_missing_accepted_status_names_question_id(tmp_path: Path) -> None:
    case = _answer_case(
        "no-status-denver",
        answer={"deciding_layer": "local", "layers": [_layer()]},
    )

    violations = check_gold_answers(_load(tmp_path, [case]))

    assert len(violations) == 1
    assert "no-status-denver" in violations[0]


def test_layer_missing_quote_or_date_names_question_id(
    tmp_path: Path,
) -> None:
    layer = _layer()
    del layer["quote"]
    del layer["date"]
    case = _answer_case(
        "bare-layer-denver",
        answer={
            "accepted_status": "accepted",
            "deciding_layer": "local",
            "layers": [layer],
        },
    )

    violations = check_gold_answers(_load(tmp_path, [case]))

    assert len(violations) == 2
    assert all("bare-layer-denver" in v for v in violations)


def test_unknown_disposition_names_question_id(tmp_path: Path) -> None:
    case = _answer_case(
        "landfill-denver",
        answer={
            "accepted_status": "rejected",
            "deciding_layer": "local",
            "layers": [_layer()],
            "action": {"disposition": "landfill"},
        },
    )

    violations = check_gold_answers(_load(tmp_path, [case]))

    assert len(violations) == 1
    assert "landfill-denver" in violations[0]


def test_preparation_step_without_key_terms_names_question_id(
    tmp_path: Path,
) -> None:
    case = _answer_case(
        "no-terms-denver",
        answer={
            "accepted_status": "accepted",
            "deciding_layer": "local",
            "layers": [_layer()],
            "action": {
                "disposition": "recycling",
                "preparation": [
                    {
                        "quote": "Rinse all containers.",
                        "source": _URL,
                        "key_terms": [],
                        "polarity": "do",
                    }
                ],
            },
        },
    )

    violations = check_gold_answers(_load(tmp_path, [case]))

    assert len(violations) == 1
    assert "no-terms-denver" in violations[0]


def _step(**fields: object) -> dict[str, object]:
    step: dict[str, object] = {
        "quote": "Rinse all containers.",
        "source": _URL,
        "key_terms": ["rinse"],
    }
    step.update(fields)
    return step


def _case_with_steps(
    case_id: str, steps: list[dict[str, object]]
) -> dict[str, object]:
    return _answer_case(
        case_id,
        answer={
            "accepted_status": "accepted",
            "deciding_layer": "local",
            "layers": [_layer()],
            "action": {"disposition": "recycling", "preparation": steps},
        },
    )


def test_preparation_step_without_polarity_names_question_id(
    tmp_path: Path,
) -> None:
    case = _case_with_steps("no-polarity-denver", [_step()])

    violations = check_gold_answers(_load(tmp_path, [case]))

    assert len(violations) == 1
    assert "no-polarity-denver" in violations[0]
    assert "step 1" in violations[0]


def test_preparation_step_with_unknown_polarity_names_question_id(
    tmp_path: Path,
) -> None:
    case = _case_with_steps(
        "maybe-polarity-denver",
        [_step(polarity="do"), _step(polarity="maybe")],
    )

    violations = check_gold_answers(_load(tmp_path, [case]))

    assert len(violations) == 1
    assert "maybe-polarity-denver" in violations[0]
    assert "step 2" in violations[0]


def test_preparation_steps_with_do_and_do_not_have_no_violation(
    tmp_path: Path,
) -> None:
    case = _case_with_steps(
        "both-polarities-denver",
        [
            _step(polarity="do"),
            _step(
                quote="Aluminum beverage cans",
                key_terms=["crush"],
                polarity="do_not",
            ),
        ],
    )

    assert check_gold_answers(_load(tmp_path, [case])) == []


def test_polarity_that_is_not_a_string_names_question_id(
    tmp_path: Path,
) -> None:
    case = _case_with_steps("bool-polarity-denver", [_step(polarity=True)])

    with pytest.raises(GoldSetError, match="bool-polarity-denver"):
        _load(tmp_path, [case])


def test_conflicted_answer_with_layer_statuses_has_no_violation(
    tmp_path: Path,
) -> None:
    state = {**_layer(layer="state", source=_OTHER_URL), "status": "accepted"}
    local = {**_layer(layer="local"), "status": "rejected"}
    case = _answer_case(
        "split-layers-denver",
        answer={"accepted_status": "conflicted", "layers": [state, local]},
    )

    violations = check_gold_answers(
        _load(tmp_path, [case], [_source(), _source(url=_OTHER_URL)])
    )

    assert violations == []


def test_an_unconfirmed_answer_needs_no_deciding_layer(tmp_path: Path) -> None:
    case = _answer_case(
        "silent-city-denver",
        answer={"accepted_status": "not_confirmed", "layers": [_layer()]},
    )

    assert check_gold_answers(_load(tmp_path, [case])) == []


@pytest.mark.parametrize("status", ["conflicted", "not_confirmed"])
def test_undecided_answer_with_deciding_layer_or_action_names_question_id(
    tmp_path: Path, status: str
) -> None:
    state = {**_layer(layer="state", source=_OTHER_URL), "status": "accepted"}
    local = {**_layer(layer="local"), "status": "rejected"}
    case = _answer_case(
        "split-but-decided-denver",
        answer={
            "accepted_status": status,
            "deciding_layer": "local",
            "layers": [state, local],
            "action": {"disposition": "trash"},
        },
    )

    violations = check_gold_answers(
        _load(tmp_path, [case], [_source(), _source(url=_OTHER_URL)])
    )

    assert len(violations) == 2
    assert all("split-but-decided-denver" in v for v in violations)


def test_conflicted_layer_without_status_names_question_id(
    tmp_path: Path,
) -> None:
    state = {**_layer(layer="state", source=_OTHER_URL), "status": "accepted"}
    case = _answer_case(
        "split-no-status-denver",
        answer={
            "accepted_status": "conflicted",
            "layers": [state, _layer(layer="local")],
        },
    )

    violations = check_gold_answers(
        _load(tmp_path, [case], [_source(), _source(url=_OTHER_URL)])
    )

    assert len(violations) == 1
    assert "split-no-status-denver" in violations[0]


def test_real_gold_answers_are_complete(real_gold_set: GoldSet) -> None:
    assert check_gold_answers(real_gold_set) == []


# -- TR-03: a verified_on date is the source's checked_on --------------------


def test_verified_on_date_differing_from_checked_on_names_question_id(
    tmp_path: Path,
) -> None:
    case = _answer_case(
        "stale-date-denver",
        answer={
            "accepted_status": "accepted",
            "deciding_layer": "local",
            "layers": [_layer(date_label="verified_on", date="2026-11-30")],
        },
    )

    violations = check_verified_on_dates(
        _load(tmp_path, [case], [_source(checked_on="2026-12-02")])
    )

    assert len(violations) == 1
    assert "stale-date-denver" in violations[0]


def test_effective_date_may_differ_from_checked_on(tmp_path: Path) -> None:
    case = _answer_case(
        "effective-denver",
        answer={
            "accepted_status": "accepted",
            "deciding_layer": "local",
            "layers": [_layer(date_label="effective", date="2025-07-01")],
        },
    )

    violations = check_verified_on_dates(
        _load(tmp_path, [case], [_source(checked_on="2026-12-02")])
    )

    assert violations == []


def test_real_verified_on_dates_match_checked_on(
    real_gold_set: GoldSet,
) -> None:
    assert check_verified_on_dates(real_gold_set) == []


# -- AC-13: each quote appears in its source --------------------------------


def test_quote_absent_from_source_names_question_id(tmp_path: Path) -> None:
    case = _answer_case(
        "plastic-can-denver",
        answer={
            "accepted_status": "accepted",
            "deciding_layer": "local",
            "layers": [_layer(quote="Plastic beverage cans")],
        },
    )

    violations = check_quotes_in_sources(
        _load(
            tmp_path,
            [case],
            [_source(text="Aluminum beverage cans. Rinse all containers.")],
        )
    )

    assert len(violations) == 1
    assert "plastic-can-denver" in violations[0]


def test_preparation_quote_absent_from_source_names_question_id(
    tmp_path: Path,
) -> None:
    case = _answer_case(
        "crush-step-denver",
        answer={
            "accepted_status": "accepted",
            "deciding_layer": "local",
            "layers": [_layer()],
            "action": {
                "disposition": "recycling",
                "preparation": [
                    {
                        "quote": "Crush all cans.",
                        "source": _URL,
                        "key_terms": ["crush"],
                    }
                ],
            },
        },
    )

    violations = check_quotes_in_sources(
        _load(
            tmp_path,
            [case],
            [_source(text="Aluminum beverage cans. Rinse all containers.")],
        )
    )

    assert len(violations) == 1
    assert "crush-step-denver" in violations[0]


def test_quote_differing_only_in_quotes_and_whitespace_matches(
    tmp_path: Path,
) -> None:
    case = _answer_case(
        "curly-quote-denver",
        answer={
            "accepted_status": "accepted",
            "deciding_layer": "local",
            "layers": [_layer(quote="it’s  too\nsmall")],
        },
    )

    violations = check_quotes_in_sources(
        _load(
            tmp_path,
            [case],
            [_source(text="If an item is smaller, it's too small to recycle.")],
        )
    )

    assert violations == []


def test_real_gold_quotes_appear_in_their_sources(
    real_gold_set: GoldSet,
) -> None:
    assert check_quotes_in_sources(real_gold_set) == []


# -- AC-14: every case type is present --------------------------------------


def test_missing_case_types_are_each_named(tmp_path: Path) -> None:
    gold_set = _load(tmp_path, [_answer_case(), _refusal_case()])

    violations = check_case_types_present(gold_set)

    assert len(violations) == 7
    assert any("outside_colorado" in v for v in violations)
    assert not any("unknown_item" in v for v in violations)


def test_real_gold_set_holds_every_case_type(real_gold_set: GoldSet) -> None:
    assert check_case_types_present(real_gold_set) == []


# -- AC-61: every case is verified -------------------------------------------


def test_unverified_questions_are_each_named(tmp_path: Path) -> None:
    gold_set = _load(
        tmp_path,
        [
            _answer_case("draft-one-denver", verified=False),
            _refusal_case("draft-two-denver", verified=False),
            _answer_case("checked-denver", verified=True),
        ],
    )

    violations = check_verified(gold_set)

    assert len(violations) == 2
    assert any("draft-one-denver" in v for v in violations)
    assert any("draft-two-denver" in v for v in violations)


def test_real_gold_set_is_verified(real_gold_set: GoldSet) -> None:
    assert check_verified(real_gold_set) == []


# -- AC-62: query, material, qualifier ---------------------------------------


def test_empty_query_names_question_id(tmp_path: Path) -> None:
    violations = check_query_and_material(
        _load(tmp_path, [_answer_case("blank-query-denver", query="  ")])
    )

    assert len(violations) == 1
    assert "blank-query-denver" in violations[0]


def test_null_material_on_gold_answer_names_question_id(
    tmp_path: Path,
) -> None:
    violations = check_query_and_material(
        _load(tmp_path, [_answer_case("no-material-denver", material=None)])
    )

    assert len(violations) == 1
    assert "no-material-denver" in violations[0]


def test_null_material_on_gold_refusal_is_allowed(tmp_path: Path) -> None:
    violations = check_query_and_material(
        _load(tmp_path, [_refusal_case("mattress-denver", material=None)])
    )

    assert violations == []


def test_empty_qualifier_names_question_id(tmp_path: Path) -> None:
    violations = check_query_and_material(
        _load(tmp_path, [_answer_case("blank-qualifier-denver", qualifier="")])
    )

    assert len(violations) == 1
    assert "blank-qualifier-denver" in violations[0]


def test_real_gold_cases_name_query_and_material(
    real_gold_set: GoldSet,
) -> None:
    assert check_query_and_material(real_gold_set) == []


def test_the_owner_verified_every_newer_question() -> None:
    unverified = [
        violation
        for file in ("colorado-gold-new.yaml", "colorado-gold-held-out.yaml")
        for violation in check_verified(load_gold_set(CASES_DIR / file))
    ]

    assert unverified == []


@pytest.mark.parametrize(
    "file",
    [
        "colorado-gold-new.yaml",
        "colorado-gold-held-out.yaml",
        "colorado-gold-revised.yaml",
    ],
)
def test_the_other_gold_files_are_sound(
    file: str,
) -> None:
    gold_set = load_gold_set(CASES_DIR / file)

    assert [
        violation
        for check in (
            check_answer_or_refusal,
            check_gold_answers,
            check_query_and_material,
            check_quotes_in_sources,
            check_verified_on_dates,
        )
        for violation in check(gold_set)
    ] == []


def test_every_revised_answer_stands_in_for_one_of_the_owners() -> None:
    owners = {q.id for q in load_gold_set().questions}
    revised = load_gold_set(CASES_DIR / "colorado-gold-revised.yaml")

    assert {q.id for q in revised.questions} <= owners
