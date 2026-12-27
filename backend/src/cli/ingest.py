"""Run ingestion on a registered source and print its pending batch.

Usage::

    python -m src.cli ingest --source <url>

Fetches the registered address (INV-LLM-006), reads it into text, asks
the extraction model, anchors each proposal and has Jev read it, and
commits a pending batch of proposals; nothing it writes is a rule
(INV-LLM-003). The model is the cheapest one the stored eval report
(eval/extraction-models.json) shows clearing the bar, else Sonnet (D50). While
Jev is unreachable the run is committed as waiting and sleeps, for up to
a day. Needs ANTHROPIC_API_KEY and TYPESAFE_API_KEY.
"""

import argparse
import logging
import sys
from pathlib import Path
from typing import Final, NoReturn, cast

from opentelemetry import trace
from opentelemetry.trace import StatusCode
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from src.application.fail_stalled_runs import FailStalledRuns
from src.application.ingest_source import IngestionRunFailedError, IngestSource
from src.config import settings
from src.domain.exceptions import (
    EntityNotFoundError,
    SourceDocumentPlaceConflictError,
)
from src.domain.ingestion.extraction_llm import (
    DISPOSITION_WORDS,
    ExtractionLLM,
)
from src.domain.ingestion.jev import JevJudge, JevRead
from src.domain.ingestion.model_choice import (
    ModelReportError,
    choose_extraction_model,
    models_clearing_bar,
)
from src.domain.ingestion.proposals import (
    AliasProposal,
    AliasProposalState,
    IngestionBatch,
    RuleProposal,
    RuleProposalState,
)
from src.domain.ingestion.run_lock import IngestionRunInProgressError
from src.domain.ingestion.source_fetcher import (
    FetchError,
    SourceFetcher,
    SourceReader,
    UnreadableSourceError,
)
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.material_repo import PgMaterialRepo
from src.infra.db.repos.rule_repo import PgRuleRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from src.infra.db.session import get_engine
from src.infra.db.source_run_lock import PgSourceRunLock
from src.infra.external.extraction_client import AnthropicExtractionClient
from src.infra.external.jev_client import TypesafeJevClient
from src.infra.external.source_fetcher import HttpSourceFetcher
from src.infra.external.source_reader import SourceFormatReader
from src.infra.telemetry import telemetry

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

MODEL_REPORT_PATH: Final = (
    Path(__file__).resolve().parents[2] / "eval" / "extraction-models.json"
)
_WORDS: Final = {
    disposition: word for word, disposition in DISPOSITION_WORDS.items()
}


def _fail(message: str) -> NoReturn:
    # An exit is not an exception to the tracer, so the run would look fine.
    trace.get_current_span().set_status(StatusCode.ERROR)
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(1)


def _format_read(read: JevRead | None) -> str:
    if read is None:
        return "  Jev: not read"
    answers = ", ".join(
        f"{key} {answer.choice} {answer.probability:.2f}"
        for key, answer in read.answers.items()
    )
    return f"  Jev: {answers}"


def _format_rule(rule: RuleProposal) -> list[str]:
    qualified = f" ({rule.qualifier})" if rule.qualifier else ""
    lines = [
        f"- {rule.material}{qualified}"
        + f" [{rule.accepted_status}, {_WORDS[rule.disposition]}]",
        f"  Quote: {rule.quote}",
        f"  Source wording: {rule.source_wording}",
        f"  Support: {rule.stated_support}",
    ]
    for step in rule.steps:
        quoted = step.quote if step.quote is not None else "no passage found"
        lines.append(f"  Step: {step.stated_support} (quote: {quoted})")
    if rule.effective_from is not None:
        lines.append(f"  Effective from: {rule.effective_from.isoformat()}")
    lines.append(_format_read(rule.jev_read))
    if rule.state is RuleProposalState.FAILED:
        lines.append(f"  Jev rejected it {rule.jev_failures} times")
    return lines


def _format_alias(alias: AliasProposal) -> list[str]:
    flag = (
        " [Jev rejected]"
        if alias.state is AliasProposalState.JEV_REJECTED
        else ""
    )
    return [
        f"- {alias.alias} -> {alias.material}: {alias.reason}{flag}",
        _format_read(alias.jev_read),
    ]


def format_batch(batch: IngestionBatch, source_url: str) -> str:
    failed = [r for r in batch.rules if r.state is RuleProposalState.FAILED]
    kept = [r for r in batch.rules if r.state is not RuleProposalState.FAILED]
    lines = [
        f"Batch {batch.id}: {batch.state}, run {batch.run_state}",
        f"Source: {source_url}",
        f"Model: {batch.model_id} (prompt {batch.prompt_version})",
        "",
        f"Failed rules ({len(failed)}):",
    ]
    for rule in failed:
        lines.extend(_format_rule(rule))
    lines.append(f"Rules ({len(kept)}):")
    for rule in kept:
        lines.extend(_format_rule(rule))
    lines.append(f"Dropped rules ({len(batch.dropped)}):")
    lines.extend(
        f"- {rule.material}: {rule.stated_support}" for rule in batch.dropped
    )
    lines.append(f"Aliases ({len(batch.aliases)}):")
    for alias in batch.aliases:
        lines.extend(_format_alias(alias))
    lines.append(f"Parent materials ({len(batch.parents)}):")
    lines.extend(f"- {p.name}: {', '.join(p.children)}" for p in batch.parents)
    lines.append("Catch-all:")
    for catch_all in batch.catch_alls:
        lines.append(f"- {catch_all.stated_support}")
        quoted = catch_all.quote or "no passage found"
        lines.append(f"  Quote: {quoted}")
    if not batch.catch_alls:
        lines.append("- none")
    return "\n".join(lines)


@tracer.start_as_current_span("ingest_source")
def ingest_and_report(
    url: str,
    engine: Engine,
    *,
    fetcher: SourceFetcher,
    reader: SourceReader,
    llm: ExtractionLLM,
    judge: JevJudge,
) -> str:
    """Run, commit and print the batch; exit 1 on a refusal or failure.

    A failed extraction or verification is committed as a failed run, so
    the run status shows it; a refusal before extraction commits nothing,
    as does a second run on a source a run already holds. First, any
    committed run whose process has gone is committed failed.
    """
    span = trace.get_current_span()
    span.set_attributes({"url.full": url, "gen_ai.request.model": llm.model_id})
    run_lock = PgSourceRunLock(engine)
    with Session(engine) as session:
        ingestion_repo = PgIngestionRepo(session)
        _ = FailStalledRuns(
            ingestion_repo=ingestion_repo,
            run_lock=run_lock,
            commit=session.commit,
        ).execute()
        use_case = IngestSource(
            ingestion_repo=ingestion_repo,
            jurisdiction_repo=PgJurisdictionRepo(session),
            source_repo=PgSourceDocumentRepo(session),
            rule_repo=PgRuleRepo(session),
            material_repo=PgMaterialRepo(session),
            fetcher=fetcher,
            reader=reader,
            llm=llm,
            judge=judge,
            run_lock=run_lock,
            commit_progress=session.commit,
        )
        try:
            batch = use_case.execute(url)
        except IngestionRunFailedError as exc:
            session.commit()
            _fail(str(exc))
        except EntityNotFoundError:
            session.rollback()
            _fail(
                f"{url} is not registered; register it first with"
                + " `python -m src.cli sources register`"
            )
        except IngestionRunInProgressError:
            session.rollback()
            _fail(
                f"another ingestion run on {url} is already in progress;"
                + " try again once it ends"
            )
        except (FetchError, UnreadableSourceError) as exc:
            session.rollback()
            _fail(f"could not read {url}: {exc}")
        except SourceDocumentPlaceConflictError as exc:
            session.rollback()
            _fail(str(exc))
        except Exception:
            session.rollback()
            raise
        session.commit()
    span.set_attributes(
        {
            "ingestion.batch_id": str(batch.id),
            "ingestion.rules": len(batch.rules),
            "ingestion.rules_failed": sum(
                r.state is RuleProposalState.FAILED for r in batch.rules
            ),
            "ingestion.rules_dropped": len(batch.dropped),
            "ingestion.aliases": len(batch.aliases),
        }
    )
    report = format_batch(batch, url)
    print(report)
    return report


def choose_model() -> str:
    """The model to extract with, from the last eval's report."""
    if not MODEL_REPORT_PATH.exists():
        return choose_extraction_model(frozenset())
    try:
        cleared = models_clearing_bar(
            MODEL_REPORT_PATH.read_text(encoding="utf-8")
        )
    except ModelReportError as exc:
        _fail(f"{MODEL_REPORT_PATH}: {exc}")
    return choose_extraction_model(cleared)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli ingest",
        description="Extract a registered source into a pending batch.",
    )
    _ = parser.add_argument(
        "--source",
        required=True,
        metavar="URL",
        help="A registered address (python -m src.cli sources register).",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    if not settings.anthropic_api_key:
        _fail("ANTHROPIC_API_KEY is not set; extraction needs it")
    if not settings.typesafe_api_key:
        _fail("TYPESAFE_API_KEY is not set; Jev reads every proposal")

    model_id = choose_model()
    logger.info("ingest: extracting with model=%s", model_id)
    with telemetry("recyclable-ingestion"):
        _ = ingest_and_report(
            cast(str, args.source),
            get_engine(),
            fetcher=HttpSourceFetcher(),
            reader=SourceFormatReader(),
            llm=AnthropicExtractionClient.for_api(
                api_key=settings.anthropic_api_key, model_id=model_id
            ),
            judge=TypesafeJevClient(settings.typesafe_api_key),
        )
