"""Offline checks of the per-model extraction report (no model call)."""

import dataclasses
import json
from dataclasses import replace
from datetime import date

from src.domain.ingestion.extraction_llm import ExtractedNote, Extraction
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
    rescore_saved_output,
    saved_extraction,
    score_model_output,
    score_model_outputs,
    scored_output,
    scored_proposal,
)
from tests.regression.extraction_scoring import (
    ExtractedAlias as ScoredAlias,
)
from tests.regression.extraction_scoring import (
    ExtractedRule as ScoredRule,
)
from tests.regression.extraction_scoring import (
    ExtractionReport,
    score_extraction,
)
from tests.regression.extraction_set import load_extraction_set
from tests.utils.fakes.extraction_llm import (
    DENVER_PAGE,
    source_extraction,
)


def test_the_denver_cases_scored_against_themselves_clear_the_bar() -> None:
    denver_set = for_source(load_extraction_set(), DENVER_PAGE)
    rules, aliases = scored_output(source_extraction(DENVER_PAGE), DENVER_PAGE)

    report = score_extraction(denver_set, rules, aliases)

    assert report.invented == ()
    assert report.missed_ids == ()
    assert report.wrong_fields == ()
    assert report.aliases_missed_ids == ()
    assert report.clears_bar


def test_the_scored_quote_is_the_source_wording_not_the_stated_support() -> (
    None
):
    extraction = source_extraction(DENVER_PAGE)

    rules, _ = scored_output(extraction, DENVER_PAGE)

    assert [r.quote for r in rules] == [
        r.source_wording for r in extraction.rules
    ]
    assert all(r.stated_support != r.source_wording for r in extraction.rules)


def test_a_scored_proposal_quotes_its_anchored_passage() -> None:
    extracted = source_extraction(DENVER_PAGE).rules[0]
    anchored = replace(
        RuleProposal.from_extracted(extracted), quote="the anchored passage"
    )

    scored = scored_proposal(DENVER_PAGE, anchored)

    assert scored.quote == "the anchored passage"
    assert scored.source == DENVER_PAGE


def test_an_unanchored_proposal_is_scored_on_its_source_wording() -> None:
    extracted = source_extraction(DENVER_PAGE).rules[0]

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
    extraction = source_extraction(DENVER_PAGE)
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
        sources=[DENVER_PAGE],
        prompt_version="extract_rules_v4",
        scored_on=date(2026, 12, 14),
    )
    assert choose_extraction_model(models_clearing_bar(stored)) == (
        SONNET_MODEL_ID
    )


def test_the_report_entry_says_whether_preparation_was_scored() -> None:
    denver_set = for_source(load_extraction_set(), DENVER_PAGE)
    report = score_model_output(
        denver_set, source_extraction(DENVER_PAGE), DENVER_PAGE, _denver_text()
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
    rules, aliases = scored_output(source_extraction(DENVER_PAGE), DENVER_PAGE)
    passing = score_extraction(denver_set, rules, aliases)
    failing = score_extraction(denver_set, [], [])

    report = model_report(
        [
            ModelResult(HAIKU_MODEL_ID, failing),
            ModelResult("claude-sonnet-5-5", None, error="reply was not JSON"),
            ModelResult(OPUS_MODEL_ID, passing),
        ],
        sources=[DENVER_PAGE],
        prompt_version="extract_rules_v1",
        scored_on=date(2026, 12, 13),
    )

    assert models_clearing_bar(report) == frozenset({OPUS_MODEL_ID})


_METALS_NOTE = "All items should be empty and free of food residue."


def _without_step(extraction: Extraction, step: str) -> Extraction:
    return replace(
        extraction,
        rules=tuple(
            replace(rule, steps=tuple(s for s in rule.steps if s != step))
            for rule in extraction.rules
        ),
    )


def test_a_listed_note_is_scored_in_each_rule_it_covers() -> None:
    denver_set = for_source(load_extraction_set(), DENVER_PAGE)
    copied = source_extraction(DENVER_PAGE)
    listed = replace(
        _without_step(copied, _METALS_NOTE),
        notes=(ExtractedNote(_METALS_NOTE, covers="Metals. Accepted"),),
    )
    unlisted = _without_step(copied, _METALS_NOTE)

    report = score_model_output(denver_set, listed, DENVER_PAGE, _denver_text())

    assert report == score_model_output(
        denver_set, copied, DENVER_PAGE, _denver_text()
    )
    assert report != score_model_output(
        denver_set, unlisted, DENVER_PAGE, _denver_text()
    )


# A rule as prompt v4's eval run saved it: no notes, the code's enum values.
_SAVED_V4 = {
    "rules": [
        {
            "material": "aluminum can",
            "source_wording": "Aluminum beverage cans",
            "stated_support": "Aluminum beverage cans are accepted.",
            "accepted_status": "accepted",
            "disposition": "curbside_recycle",
            "steps": [_METALS_NOTE],
            "effective_from": None,
            "qualifier": None,
            "material_slug": None,
        }
    ],
    "aliases": [
        {"material": "aluminum can", "alias": "soda can", "reason": "Soda."}
    ],
    "parents": [{"name": "metal can", "children": ["aluminum can"]}],
    "catch_all": None,
}


def test_a_saved_output_without_notes_loads_with_none() -> None:
    extraction = saved_extraction(json.dumps(_SAVED_V4))

    [rule] = extraction.rules
    assert rule.material == "aluminum can"
    assert rule.steps == (_METALS_NOTE,)
    assert extraction.notes == ()
    assert extraction.parents[0].children == ("aluminum can",)


def test_a_saved_output_round_trips_as_the_live_eval_writes_it() -> None:
    extraction = replace(
        source_extraction(DENVER_PAGE),
        notes=(ExtractedNote(_METALS_NOTE, covers="Metals. Accepted"),),
    )
    saved = json.dumps(dataclasses.asdict(extraction), default=str)

    assert saved_extraction(saved) == extraction


def test_a_saved_output_is_rescored_as_a_run_would_store_it() -> None:
    denver_set = for_source(load_extraction_set(), DENVER_PAGE)
    extraction = source_extraction(DENVER_PAGE)
    saved = json.dumps(dataclasses.asdict(extraction), default=str)

    report = rescore_saved_output(
        denver_set, saved, DENVER_PAGE, _denver_text()
    )

    assert report == score_model_output(
        denver_set, extraction, DENVER_PAGE, _denver_text()
    )
    assert report.clears_bar


def _all_sources_report() -> ExtractionReport:
    """Every eval source's expected output, scored unanchored as one
    model's output."""
    extraction_set = load_extraction_set()
    rules: list[ScoredRule] = []
    aliases: list[ScoredAlias] = []
    for source in extraction_set.sources:
        source_rules, source_aliases = scored_output(
            source_extraction(source.url), source.url
        )
        rules.extend(source_rules)
        aliases.extend(source_aliases)
    return score_extraction(extraction_set, rules, aliases)


def test_all_three_sources_scored_against_themselves_clear_the_bar() -> None:
    extraction_set = load_extraction_set()

    report = _all_sources_report()

    assert len(extraction_set.sources) == 3
    assert report.found.total == len(extraction_set.rules)
    assert report.invented == ()
    assert report.missed_ids == ()
    assert report.clears_bar


def test_a_model_s_outputs_are_scored_against_every_source_s_cases() -> None:
    extraction_set = load_extraction_set()
    outputs = [
        (source.url, source.text, source_extraction(source.url))
        for source in extraction_set.sources
    ]

    report = score_model_outputs(extraction_set, outputs)

    assert report.found.total == len(extraction_set.rules)
    assert report.anchored.total == sum(
        len(extraction.rules) for _, _, extraction in outputs
    )
    assert {r.source for r in report.invented} <= {
        s.url for s in extraction_set.sources
    }


def test_the_cheapest_model_clearing_the_full_set_is_chosen() -> None:
    extraction_set = load_extraction_set()
    passing = _all_sources_report()
    failing = score_model_outputs(extraction_set, [])

    report = model_report(
        [
            ModelResult(HAIKU_MODEL_ID, failing),
            ModelResult(SONNET_MODEL_ID, passing),
            ModelResult(OPUS_MODEL_ID, passing),
        ],
        sources=[s.url for s in extraction_set.sources],
        prompt_version="extract_rules_v9",
        scored_on=date(2026, 12, 14),
    )

    assert json.loads(report)["sources"] == [
        s.url for s in extraction_set.sources
    ]
    assert choose_extraction_model(models_clearing_bar(report)) == (
        SONNET_MODEL_ID
    )
