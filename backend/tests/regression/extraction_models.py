"""Scoring one model's extraction, and the per-model report it feeds.

The report file is what `model_choice.models_clearing_bar` reads: its
`models` entries carry `model_id`, `clears_bar` and `preparation_scored`.
`clears_bar` is D6's full bar; `clears_bar_without_preparation` keeps the
share over the other fields alone as a diagnostic.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from pydantic import TypeAdapter

from src.domain.ingestion.anchoring import SourcePassages
from src.domain.ingestion.extraction_llm import DISPOSITION_WORDS, Extraction
from src.domain.ingestion.notes import anchor_notes
from src.domain.ingestion.proposals import RuleProposal
from src.domain.ingestion.verification import anchor_rule
from tests.regression.extraction_scoring import (
    ExtractedAlias as ScoredAlias,
)
from tests.regression.extraction_scoring import (
    ExtractedRule as ScoredRule,
)
from tests.regression.extraction_scoring import (
    ExtractionReport,
    Share,
    score_extraction,
)
from tests.regression.extraction_set import ExtractionSet

_WORDS = {disposition: word for word, disposition in DISPOSITION_WORDS.items()}
_SAVED: TypeAdapter[Extraction] = TypeAdapter(Extraction)


def scored_output(
    extraction: Extraction, source_url: str
) -> tuple[list[ScoredRule], list[ScoredAlias]]:
    """An extraction as the scorer reads it, unanchored: each rule quoted
    by the model's source wording."""
    rules = [
        ScoredRule(
            source=source_url,
            material=rule.material,
            quote=rule.source_wording,
            accepted_status=rule.accepted_status.value,
            disposition=_WORDS[rule.disposition],
            preparation=rule.steps,
            effective_from=rule.effective_from,
            qualifier=rule.qualifier,
        )
        for rule in extraction.rules
    ]
    children = {parent.name: parent.children for parent in extraction.parents}
    aliases = [
        ScoredAlias(
            source=source_url,
            alias=alias.alias,
            material=alias.material,
            children=children.get(alias.material, ()),
        )
        for alias in extraction.aliases
    ]
    return rules, aliases


def scored_proposal(source_url: str, rule: RuleProposal) -> ScoredRule:
    """A proposal as the scorer reads it: quoted from its anchored passage,
    or from the model's source wording when anchoring found none."""
    return ScoredRule(
        source=source_url,
        material=rule.material,
        quote=rule.quote if rule.quote is not None else rule.source_wording,
        accepted_status=rule.accepted_status.value,
        disposition=_WORDS[rule.disposition],
        preparation=tuple(
            step.quote or step.stated_support for step in rule.steps
        ),
        effective_from=rule.effective_from,
        qualifier=rule.qualifier,
    )


def score_model_output(
    extraction_set: ExtractionSet,
    extraction: Extraction,
    source_url: str,
    source_text: str,
) -> ExtractionReport:
    """One model's extraction scored as a run would keep it: each rule and
    step quoted from the passage anchoring finds, and the notes covering it
    copied into its steps, so steps are scored too. A rule anchoring finds
    no passage for keeps its source wording."""
    return score_model_outputs(
        extraction_set, [(source_url, source_text, extraction)]
    )


def _anchored_rules(
    extraction: Extraction, source_url: str, source_text: str
) -> list[ScoredRule]:
    passages = SourcePassages(source_text)
    notes = anchor_notes(passages, extraction.notes)
    rules: list[ScoredRule] = []
    for extracted in extraction.rules:
        rule = RuleProposal.from_extracted(extracted)
        anchored = anchor_rule(passages, rule, notes=notes)
        rules.append(
            scored_proposal(
                source_url, rule if anchored is None else anchored[0]
            )
        )
    return rules


def score_model_outputs(
    extraction_set: ExtractionSet,
    outputs: Sequence[tuple[str, str, Extraction]],
) -> ExtractionReport:
    """One model's extractions of several sources, each given as its
    address, its text and the extraction, scored together against the set
    as `score_model_output` scores one."""
    rules: list[ScoredRule] = []
    aliases: list[ScoredAlias] = []
    for source_url, source_text, extraction in outputs:
        rules.extend(_anchored_rules(extraction, source_url, source_text))
        aliases.extend(scored_output(extraction, source_url)[1])
    return score_extraction(extraction_set, rules, aliases)


def saved_extraction(saved: str) -> Extraction:
    """An extraction as the live eval saves it; an output saved before
    prompt v5 has no notes."""
    return _SAVED.validate_json(saved)


def rescore_saved_output(
    extraction_set: ExtractionSet,
    saved: str,
    source_url: str,
    source_text: str,
) -> ExtractionReport:
    """A saved output scored again offline, as `score_model_output` would."""
    return score_model_output(
        extraction_set, saved_extraction(saved), source_url, source_text
    )


def for_source(extraction_set: ExtractionSet, url: str) -> ExtractionSet:
    """The eval set narrowed to the cases of one source."""
    return ExtractionSet(
        rules=tuple(r for r in extraction_set.rules if r.source == url),
        aliases=tuple(a for a in extraction_set.aliases if a.source == url),
        catch_alls=tuple(
            c for c in extraction_set.catch_alls if c.source == url
        ),
        sources=tuple(s for s in extraction_set.sources if s.url == url),
    )


def _share(share: Share) -> dict[str, int]:
    return {"count": share.count, "total": share.total}


@dataclass(frozen=True)
class ModelResult:
    model_id: str
    report: ExtractionReport | None
    error: str | None = None

    def entry(self) -> dict[str, object]:
        if self.report is None:
            return {
                "model_id": self.model_id,
                "clears_bar": False,
                "error": self.error,
            }
        return {
            "model_id": self.model_id,
            "clears_bar": (
                self.report.clears_bar and self.report.preparation_scored
            ),
            "clears_bar_without_preparation": self.report.clears_bar,
            "invented": len(self.report.invented),
            "missed": list(self.report.missed_ids),
            "found": _share(self.report.found),
            "anchored": _share(self.report.anchored),
            "fields_right": _share(self.report.fields_right),
            "steps_right": _share(self.report.steps_right),
            "preparation_scored": self.report.preparation_scored,
            "aliases_found": len(self.report.aliases_found_ids),
            "aliases_missed": list(self.report.aliases_missed_ids),
        }


def model_report(
    results: list[ModelResult],
    *,
    sources: Sequence[str],
    prompt_version: str,
    scored_on: date,
) -> str:
    return json.dumps(
        {
            "sources": list(sources),
            "prompt_version": prompt_version,
            "scored_on": scored_on.isoformat(),
            "models": [result.entry() for result in results],
        },
        indent=2,
    )
