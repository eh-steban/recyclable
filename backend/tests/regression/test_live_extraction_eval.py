"""Live eval: Haiku, Sonnet and Opus each extract every eval source.

Run (billable; collected only when named, see conftest.py):

    docker compose exec -e ANTHROPIC_API_KEY app-backend pytest -s \\
        tests/regression/test_live_extraction_eval.py::test_each_model_is_scored_on_every_source

Each model reads each source's snapshot from extraction-eval-sources.yaml
(Denver's page and FAQ, and the state list's Tables 21-23), is scored
against the whole eval set, and its scores are written to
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
    Extraction,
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
    anchor_rule,
    rule_questions,
    rule_state,
)
from src.infra.external.extraction_client import (
    EXTRACTION_PROMPT_VERSION,
    AnthropicExtractionClient,
)
from src.infra.external.jev_client import TypesafeJevClient
from src.infra.places.private_files import PRIVATE_DIR
from tests.regression.extraction_models import (
    ModelResult,
    model_report,
    score_model_outputs,
    scored_proposal,
)
from tests.regression.extraction_scoring import (
    JudgedRule,
    calibrate,
    format_calibration,
    format_report,
)
from tests.regression.extraction_set import (
    EvalSource,
    ExtractionSet,
    load_extraction_set,
)

_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
# Each model's raw extraction, kept so scoring can be redone offline.
_OUTPUTS_DIR = PRIVATE_DIR / "eval" / "extraction-outputs"
if not _API_KEY:
    raise RuntimeError(
        "the live extraction eval makes billable Haiku, Sonnet and Opus"
        + " calls: set ANTHROPIC_API_KEY"
    )


# The place each eval source's layer names, as a run would display it.
_PLACES = {
    SourceLayer.LOCAL: "City and County of Denver, Colorado",
    SourceLayer.STATE: "Colorado, United States",
}


def _request(source: EvalSource) -> ExtractionRequest:
    layer = SourceLayer(source.layer)
    return ExtractionRequest(
        place=_PLACES[layer], layer=layer, source_text=source.text
    )


def _run(model_id: str, extraction_set: ExtractionSet) -> ModelResult:
    client = AnthropicExtractionClient.for_api(
        api_key=_API_KEY, model_id=model_id
    )
    outputs: list[tuple[str, str, Extraction]] = []
    for n, source in enumerate(extraction_set.sources, start=1):
        try:
            extraction = client.extract(_request(source))
        except ExtractionError as exc:
            print(f"{model_id}: extraction of {source.url} failed: {exc}")
            return ModelResult(model_id, None, error=str(exc))
        _OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
        _ = (_OUTPUTS_DIR / f"{model_id}-source-{n}.json").write_text(
            json.dumps(dataclasses.asdict(extraction), default=str, indent=1),
            encoding="utf-8",
        )
        outputs.append((source.url, source.text, extraction))
    report = score_model_outputs(extraction_set, outputs)
    print(f"== {model_id}\n{format_report(report)}")
    return ModelResult(model_id, report)


def test_each_model_is_scored_on_every_source() -> None:
    extraction_set = load_extraction_set()
    assert len(extraction_set.sources) == 3

    results = [_run(model_id, extraction_set) for model_id in EXTRACTION_MODELS]

    MODEL_REPORT_PATH.parent.mkdir(exist_ok=True)
    _ = MODEL_REPORT_PATH.write_text(
        model_report(
            results,
            sources=[s.url for s in extraction_set.sources],
            prompt_version=EXTRACTION_PROMPT_VERSION,
            scored_on=datetime.now(tz=UTC).date(),
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {MODEL_REPORT_PATH}")
    assert [r.model_id for r in results] == list(EXTRACTION_MODELS)


def _judge_source(
    client: AnthropicExtractionClient, judge: JevJudge, source: EvalSource
) -> list[JudgedRule]:
    extraction = client.extract(_request(source))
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
        state = rule_state(passages, passage, rule, source_title=source.title)
        answers = judge.ask(state, rule_questions(rule))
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
