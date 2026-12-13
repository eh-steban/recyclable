"""Live eval: Haiku, Sonnet and Opus each extract Denver's accepted-items page.

Run (billable; collected only when named, see conftest.py):

    docker compose exec -e ANTHROPIC_API_KEY app-backend \\
        pytest tests/regression/test_live_extraction_eval.py -s

Each model reads the page's snapshot from extraction-eval-sources.yaml,
is scored against the page's eval cases, and its scores are written to
eval/extraction-models.json, which `ingest` reads to choose its model. A
model missing the bar is the measurement, not a test failure.
"""

import os
from datetime import UTC, datetime

from src.cli.ingest import MODEL_REPORT_PATH
from src.domain.ingestion.extraction_llm import (
    ExtractionError,
    ExtractionRequest,
)
from src.domain.ingestion.model_choice import EXTRACTION_MODELS
from src.domain.ingestion.registered_source import SourceLayer
from src.infra.external.extraction_client import (
    EXTRACTION_PROMPT_VERSION,
    AnthropicExtractionClient,
)
from tests.regression.extraction_models import (
    ModelResult,
    for_source,
    model_report,
    score_model_output,
)
from tests.regression.extraction_scoring import format_report
from tests.regression.extraction_set import load_extraction_set
from tests.utils.fakes.extraction_llm import DENVER_PAGE

_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
if not _API_KEY:
    raise RuntimeError(
        "the live extraction eval makes billable Haiku, Sonnet and Opus"
        + " calls: set ANTHROPIC_API_KEY"
    )


def _run(model_id: str, request: ExtractionRequest) -> ModelResult:
    denver_set = for_source(load_extraction_set(), DENVER_PAGE)
    client = AnthropicExtractionClient.for_api(
        api_key=_API_KEY, model_id=model_id
    )
    try:
        extraction = client.extract(request)
    except ExtractionError as exc:
        print(f"{model_id}: extraction failed: {exc}")
        return ModelResult(model_id, None, error=str(exc))
    report = score_model_output(denver_set, extraction, DENVER_PAGE)
    print(f"== {model_id}\n{format_report(report)}")
    return ModelResult(model_id, report)


def test_each_model_is_scored_on_the_denver_page() -> None:
    source = load_extraction_set().source(DENVER_PAGE)
    assert source is not None
    request = ExtractionRequest(
        place="City and County of Denver, Colorado",
        layer=SourceLayer.LOCAL,
        source_text=source.text,
    )

    results = [_run(model_id, request) for model_id in EXTRACTION_MODELS]

    MODEL_REPORT_PATH.parent.mkdir(exist_ok=True)
    _ = MODEL_REPORT_PATH.write_text(
        model_report(
            results,
            source_url=DENVER_PAGE,
            prompt_version=EXTRACTION_PROMPT_VERSION,
            scored_on=datetime.now(tz=UTC).date(),
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {MODEL_REPORT_PATH}")
    assert [r.model_id for r in results] == list(EXTRACTION_MODELS)
