"""Live eval: Haiku, Sonnet and Opus each extract Denver's accepted-items page.

Run (billable; collected only when named, see conftest.py):

    docker compose exec -e ANTHROPIC_API_KEY app-backend pytest -s \\
        tests/regression/test_live_extraction_eval.py::test_each_model_is_scored_on_the_denver_page

Each model reads the page's snapshot from extraction-eval-sources.yaml,
is scored against the page's eval cases, and its scores are written to
eval/extraction-models.json, which `ingest` reads to choose its model. A
model missing the bar is the measurement, not a test failure.

The calibration (Task 3.5, AC-46) also asks Jev, once per anchored rule,
about every eval source; it needs TYPESAFE_API_KEY too:

    docker compose exec -e ANTHROPIC_API_KEY -e TYPESAFE_API_KEY \\
        app-backend pytest -s \\
        tests/regression/test_live_extraction_eval.py::test_calibration

It prints the threshold and the anchoring cut-off to set in
JEV_THRESHOLD and ANCHOR_MIN_RATIO; the owner sets them.
"""

import dataclasses
import json
import os
from datetime import UTC, datetime

from src.cli.ingest import MODEL_REPORT_PATH
from src.domain.ingestion.anchoring import SourcePassages
from src.domain.ingestion.extraction_llm import (
    ExtractionError,
    ExtractionRequest,
)
from src.domain.ingestion.jev import JevJudge, JevRead
from src.domain.ingestion.model_choice import (
    EXTRACTION_MODELS,
    choose_extraction_model,
    models_clearing_bar,
)
from src.domain.ingestion.notes import anchor_notes
from src.domain.ingestion.proposals import RuleProposal
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.ingestion.verification import (
    RULE_QUESTIONS,
    anchor_rule,
    rule_state,
)
from src.infra.external.extraction_client import (
    EXTRACTION_PROMPT_VERSION,
    AnthropicExtractionClient,
)
from src.infra.external.jev_client import TypesafeJevClient
from tests.regression.extraction_models import (
    ModelResult,
    for_source,
    model_report,
    score_model_output,
    scored_proposal,
)
from tests.regression.extraction_scoring import (
    JudgedRule,
    calibrate,
    format_calibration,
    format_report,
)
from tests.regression.extraction_set import EvalSource, load_extraction_set
from tests.utils.fakes.extraction_llm import DENVER_PAGE

_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
# Each model's raw extraction, kept so scoring can be redone offline.
_OUTPUTS_DIR = MODEL_REPORT_PATH.parent / "extraction-outputs"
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
    _OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    _ = (_OUTPUTS_DIR / f"{model_id}.json").write_text(
        json.dumps(dataclasses.asdict(extraction), default=str, indent=1),
        encoding="utf-8",
    )
    report = score_model_output(
        denver_set, extraction, DENVER_PAGE, request.source_text
    )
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


# The place each eval source's layer names, as a run would display it.
_PLACES = {
    SourceLayer.LOCAL: "City and County of Denver, Colorado",
    SourceLayer.STATE: "Colorado, United States",
}


def _judge_source(
    client: AnthropicExtractionClient, judge: JevJudge, source: EvalSource
) -> list[JudgedRule]:
    layer = SourceLayer(source.layer)
    extraction = client.extract(
        ExtractionRequest(
            place=_PLACES[layer], layer=layer, source_text=source.text
        )
    )
    passages = SourcePassages(source.text)
    notes = anchor_notes(passages, extraction.notes)
    judged: list[JudgedRule] = []
    for extracted in extraction.rules:
        rule = RuleProposal.from_extracted(extracted)
        best = passages.best(rule.stated_support)
        ratio = 0.0 if best is None else best.ratio
        anchored = anchor_rule(passages, rule, notes=notes)
        if anchored is None:
            judged.append(
                JudgedRule(scored_proposal(source.url, rule), ratio, None)
            )
            continue
        rule, passage = anchored
        answers = judge.ask(rule_state(passages, passage, rule), RULE_QUESTIONS)
        read = JevRead(model=judge.model, answers=dict(answers))
        judged.append(
            JudgedRule(scored_proposal(source.url, rule), ratio, read)
        )
    return judged


def test_calibration() -> None:
    jev_key = os.environ.get("TYPESAFE_API_KEY", "")
    if not jev_key:
        raise RuntimeError(
            "the calibration asks Jev about every anchored rule:"
            + " set TYPESAFE_API_KEY"
        )
    cleared = (
        models_clearing_bar(MODEL_REPORT_PATH.read_text(encoding="utf-8"))
        if MODEL_REPORT_PATH.exists()
        else frozenset[str]()
    )
    model_id = choose_extraction_model(cleared)
    client = AnthropicExtractionClient.for_api(
        api_key=_API_KEY, model_id=model_id
    )
    judge = TypesafeJevClient(jev_key)
    extraction_set = load_extraction_set()

    judged = [
        entry
        for source in extraction_set.sources
        for entry in _judge_source(client, judge, source)
    ]

    calibration = calibrate(extraction_set, judged)
    print(f"== calibration, {model_id} and {judge.model}")
    print(format_calibration(calibration))
    assert judged
