"""Which model extracts: the cheapest one a stored eval report clears (D6).

The model ids are pinned here; the extraction adapter refuses any other.
Until a stored report shows a model clearing the bar, runs use Sonnet
(D50). An entry clears only when its preparation steps were scored:
D6's bar counts them, and a share over status and disposition alone
does not meet it.
"""

import json
from collections.abc import Collection
from typing import Final, cast

HAIKU_MODEL_ID: Final = "claude-haiku-5-5"
SONNET_MODEL_ID: Final = "claude-sonnet-5-5"
OPUS_MODEL_ID: Final = "claude-opus-5-5"

# Cheapest first.
EXTRACTION_MODELS: Final = (HAIKU_MODEL_ID, SONNET_MODEL_ID, OPUS_MODEL_ID)


class ModelReportError(ValueError):
    """A stored eval report that does not have the expected shape."""


def choose_extraction_model(cleared: Collection[str]) -> str:
    return next((m for m in EXTRACTION_MODELS if m in cleared), SONNET_MODEL_ID)


def _cleared(entry: object) -> str | None:
    if not isinstance(entry, dict):
        raise ModelReportError("each model entry must be an object")
    fields = cast(dict[str, object], entry)
    model_id = fields.get("model_id")
    clears_bar = fields.get("clears_bar")
    preparation_scored = fields.get("preparation_scored", False)
    if (
        not isinstance(model_id, str)
        or not isinstance(clears_bar, bool)
        or not isinstance(preparation_scored, bool)
    ):
        raise ModelReportError(
            "each model entry needs a text model_id and true/false"
            + " clears_bar and preparation_scored"
        )
    return model_id if clears_bar and preparation_scored else None


def models_clearing_bar(report: str) -> frozenset[str]:
    """The models a report's `models` entries mark as clearing the bar."""
    try:
        parsed = cast(object, json.loads(report))
    except json.JSONDecodeError as exc:
        raise ModelReportError(f"the report is not JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ModelReportError("the report must be an object")
    models = cast(dict[str, object], parsed).get("models")
    if not isinstance(models, list):
        raise ModelReportError("the report's models must be a list")
    entries = cast(list[object], models)
    return frozenset(m for m in map(_cleared, entries) if m is not None)
