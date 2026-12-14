"""Offline checks of the per-model extraction report (no model call)."""

from dataclasses import replace
from datetime import date

from src.domain.ingestion.model_choice import (
    HAIKU_MODEL_ID,
    OPUS_MODEL_ID,
    SONNET_MODEL_ID,
    choose_extraction_model,
    models_clearing_bar,
)
from src.domain.ingestion.proposals import RuleProposal
from tests.regression.extraction_models import (
    ModelResult,
    for_source,
    model_report,
    score_model_output,
    scored_output,
    scored_proposal,
)
from tests.regression.extraction_scoring import score_extraction
from tests.regression.extraction_set import load_extraction_set
from tests.utils.fakes.extraction_llm import (
    DENVER_PAGE,
    denver_page_extraction,
)


def test_the_denver_cases_scored_against_themselves_clear_the_bar() -> None:
    denver_set = for_source(load_extraction_set(), DENVER_PAGE)
    rules, aliases = scored_output(denver_page_extraction(), DENVER_PAGE)

    report = score_extraction(denver_set, rules, aliases)

    assert report.invented == ()
    assert report.missed_ids == ()
    assert report.wrong_fields == ()
    assert report.aliases_missed_ids == ()
    assert report.clears_bar


def test_the_scored_quote_is_the_source_wording_not_the_stated_support() -> (
    None
):
    extraction = denver_page_extraction()

    rules, _ = scored_output(extraction, DENVER_PAGE)

    assert [r.quote for r in rules] == [
        r.source_wording for r in extraction.rules
    ]
    assert all(r.stated_support != r.source_wording for r in extraction.rules)


def test_a_scored_proposal_quotes_its_anchored_passage() -> None:
    extracted = denver_page_extraction().rules[0]
    anchored = replace(
        RuleProposal.from_extracted(extracted), quote="the anchored passage"
    )

    scored = scored_proposal(DENVER_PAGE, anchored)

    assert scored.quote == "the anchored passage"
    assert scored.source == DENVER_PAGE


def test_an_unanchored_proposal_is_scored_on_its_source_wording() -> None:
    extracted = denver_page_extraction().rules[0]

    scored = scored_proposal(
        DENVER_PAGE, RuleProposal.from_extracted(extracted)
    )

    assert scored.quote == extracted.source_wording


def _denver_text() -> str:
    source = load_extraction_set().source(DENVER_PAGE)
    assert source is not None
    return source.text


def test_a_model_whose_steps_match_no_passage_is_never_chosen() -> None:
    denver_set = for_source(load_extraction_set(), DENVER_PAGE)
    extraction = denver_page_extraction()
    reworded = replace(
        extraction,
        rules=tuple(
            replace(
                rule, steps=tuple(f"Step {n}" for n, _ in enumerate(rule.steps))
            )
            for rule in extraction.rules
        ),
    )

    report = score_model_output(
        denver_set, reworded, DENVER_PAGE, _denver_text()
    )

    assert report.preparation_scored is True
    assert any(
        field.endswith("preparation steps") for field in report.wrong_fields
    )
    entry = ModelResult(HAIKU_MODEL_ID, report).entry()
    assert entry["clears_bar"] is False
    stored = model_report(
        [ModelResult(HAIKU_MODEL_ID, report)],
        source_url=DENVER_PAGE,
        prompt_version="extract_rules_v4",
        scored_on=date(2026, 12, 14),
    )
    assert choose_extraction_model(models_clearing_bar(stored)) == (
        SONNET_MODEL_ID
    )


def test_the_report_entry_says_whether_preparation_was_scored() -> None:
    denver_set = for_source(load_extraction_set(), DENVER_PAGE)
    report = score_model_output(
        denver_set, denver_page_extraction(), DENVER_PAGE, _denver_text()
    )

    entry = ModelResult(OPUS_MODEL_ID, report).entry()

    assert entry["preparation_scored"] is True


def test_narrowing_to_a_source_keeps_only_its_cases() -> None:
    denver_set = for_source(load_extraction_set(), DENVER_PAGE)

    assert denver_set.rules
    assert {r.source for r in denver_set.rules} == {DENVER_PAGE}
    assert {a.source for a in denver_set.aliases} == {DENVER_PAGE}
    assert [s.url for s in denver_set.sources] == [DENVER_PAGE]


def test_the_report_names_the_models_that_cleared_the_bar() -> None:
    denver_set = for_source(load_extraction_set(), DENVER_PAGE)
    rules, aliases = scored_output(denver_page_extraction(), DENVER_PAGE)
    passing = score_extraction(denver_set, rules, aliases)
    failing = score_extraction(denver_set, [], [])

    report = model_report(
        [
            ModelResult(HAIKU_MODEL_ID, failing),
            ModelResult("claude-sonnet-5-5", None, error="reply was not JSON"),
            ModelResult(OPUS_MODEL_ID, passing),
        ],
        source_url=DENVER_PAGE,
        prompt_version="extract_rules_v1",
        scored_on=date(2026, 12, 13),
    )

    assert models_clearing_bar(report) == frozenset({OPUS_MODEL_ID})
