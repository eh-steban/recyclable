"""Model choice: the cheapest model a stored eval report clears, else Sonnet."""

import json

import pytest

from src.domain.ingestion.model_choice import (
    EXTRACTION_MODELS,
    HAIKU_MODEL_ID,
    OPUS_MODEL_ID,
    SONNET_MODEL_ID,
    ModelReportError,
    choose_extraction_model,
    models_clearing_bar,
)


def test_the_candidates_are_the_current_models_cheapest_first() -> None:
    assert EXTRACTION_MODELS == (
        "claude-haiku-5-5",
        "claude-sonnet-5-5",
        "claude-opus-5-5",
    )


def test_with_no_stored_report_runs_use_sonnet() -> None:
    assert choose_extraction_model(frozenset()) == SONNET_MODEL_ID


def test_the_cheapest_model_that_cleared_the_bar_is_chosen() -> None:
    cleared = frozenset({SONNET_MODEL_ID, HAIKU_MODEL_ID, OPUS_MODEL_ID})

    assert choose_extraction_model(cleared) == HAIKU_MODEL_ID


def test_sonnet_is_chosen_when_haiku_misses_the_bar() -> None:
    cleared = frozenset({SONNET_MODEL_ID, OPUS_MODEL_ID})

    assert choose_extraction_model(cleared) == SONNET_MODEL_ID


def test_a_model_outside_the_candidates_is_never_chosen() -> None:
    assert choose_extraction_model(frozenset({"claude-x"})) == SONNET_MODEL_ID


def test_the_report_names_the_models_that_cleared_the_bar() -> None:
    report = json.dumps(
        {
            "models": [
                _entry(HAIKU_MODEL_ID, clears_bar=False),
                _entry(SONNET_MODEL_ID, clears_bar=True),
                _entry(OPUS_MODEL_ID, clears_bar=True),
            ]
        }
    )

    assert models_clearing_bar(report) == frozenset(
        {SONNET_MODEL_ID, OPUS_MODEL_ID}
    )


@pytest.mark.parametrize(
    "preparation", [{"preparation_scored": False}, {}], ids=["false", "absent"]
)
def test_a_model_whose_preparation_was_not_scored_never_clears(
    preparation: dict[str, bool],
) -> None:
    """D6's bar counts preparation steps; a two-field share does not meet it."""
    report = json.dumps(
        {
            "models": [
                {"model_id": HAIKU_MODEL_ID, "clears_bar": True, **preparation},
                _entry(OPUS_MODEL_ID, clears_bar=True),
            ]
        }
    )

    cleared = models_clearing_bar(report)

    assert cleared == frozenset({OPUS_MODEL_ID})
    assert choose_extraction_model(cleared) == OPUS_MODEL_ID


def test_with_only_unscored_preparation_runs_stay_on_sonnet() -> None:
    report = json.dumps(
        {
            "models": [
                {
                    "model_id": model_id,
                    "clears_bar": True,
                    "preparation_scored": False,
                }
                for model_id in EXTRACTION_MODELS
            ]
        }
    )

    assert choose_extraction_model(models_clearing_bar(report)) == (
        SONNET_MODEL_ID
    )


def _entry(model_id: str, *, clears_bar: bool) -> dict[str, object]:
    return {
        "model_id": model_id,
        "clears_bar": clears_bar,
        "preparation_scored": True,
    }


@pytest.mark.parametrize(
    "report",
    [
        "not json",
        "[]",
        '{"models": {}}',
        '{"models": [{"model_id": 3, "clears_bar": true}]}',
        '{"models": [{"model_id": "claude-opus-5-5", "clears_bar": "yes"}]}',
        '{"models": [{"model_id": "claude-opus-5-5", "clears_bar": true,'
        + ' "preparation_scored": "yes"}]}',
    ],
)
def test_a_malformed_report_is_refused(report: str) -> None:
    with pytest.raises(ModelReportError):
        _ = models_clearing_bar(report)
