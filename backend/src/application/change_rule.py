"""ChangeRule: the owner reads a place's live rules, retires one, or
proposes a corrected version of one (D22).

A retired rule is kept and is no longer current (AC-83, AC-84). A
correction is anchored to its source's current text and read by Jev
(AC-85, AC-86), then stored as a `correction` batch replacing the live
rule, which stays current until ReviewBatch approves the correction
(AC-87 to AC-89, INV-LLM-003).
"""

import dataclasses
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from src.domain.exceptions import EntityNotFoundError, RuleNotCurrentError
from src.domain.ingestion.ingestion_repo import IngestionRepo
from src.domain.ingestion.jev import JevJudge
from src.domain.ingestion.proposals import (
    IngestionBatch,
    ProposedStep,
    RuleProposal,
)
from src.domain.ingestion.verification import verify_correction
from src.domain.knowledge_base.jurisdiction import Jurisdiction
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo
from src.domain.knowledge_base.material import Material
from src.domain.knowledge_base.material_repo import MaterialRepo
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Disposition,
    Rule,
    RuleId,
)
from src.domain.knowledge_base.rule_repo import RuleRepo
from src.domain.knowledge_base.source import SourceDocument
from src.domain.knowledge_base.source_repo import SourceRepo

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RuleCorrection:
    """The owner's version of a live rule; place, material and source are
    the live rule's."""

    accepted_status: AcceptedStatus
    disposition: Disposition
    qualifier: str | None
    effective_from: date | None
    steps: tuple[str, ...]
    stated_support: str


@dataclass(frozen=True, slots=True)
class LiveRule:
    rule: Rule
    material: Material
    source_url: str


@dataclass(frozen=True, slots=True)
class LiveRules:
    place: Jurisdiction
    rules: list[LiveRule]


class ChangeRule:
    _ingestion_repo: IngestionRepo
    _jurisdiction_repo: JurisdictionRepo
    _source_repo: SourceRepo
    _material_repo: MaterialRepo
    _rule_repo: RuleRepo
    _judge: Callable[[], JevJudge]
    _clock: Callable[[], datetime]

    def __init__(
        self,
        *,
        ingestion_repo: IngestionRepo,
        jurisdiction_repo: JurisdictionRepo,
        source_repo: SourceRepo,
        material_repo: MaterialRepo,
        rule_repo: RuleRepo,
        judge: Callable[[], JevJudge],
        clock: Callable[[], datetime],
    ) -> None:
        self._ingestion_repo = ingestion_repo
        self._jurisdiction_repo = jurisdiction_repo
        self._source_repo = source_repo
        self._material_repo = material_repo
        self._rule_repo = rule_repo
        self._judge = judge
        self._clock = clock

    def live_rules(self, place_slug: str) -> LiveRules:
        place = self._jurisdiction_repo.find_by_slug(place_slug)
        if place is None:
            raise EntityNotFoundError("Jurisdiction", place_slug)
        return self._live(place)

    def retire(self, rule_id: RuleId) -> LiveRules:
        """Retire a current rule; returns its place's live rules."""
        rule = self._current(rule_id)
        self._rule_repo.retire(rule_id, self._clock())
        logger.info("change_rule: retired rule=%s", rule_id)
        place = self._jurisdiction_repo.find_by_id(rule.jurisdiction_id)
        if place is None:
            raise EntityNotFoundError("Jurisdiction", str(rule.jurisdiction_id))
        return self._live(place)

    def propose_correction(
        self, rule_id: RuleId, correction: RuleCorrection
    ) -> IngestionBatch:
        """Store the corrected rule, anchored and read by Jev, as a pending
        batch replacing the live rule.

        Raises CorrectionNotAnchoredError or JevUnavailable, storing
        nothing.
        """
        rule = self._current(rule_id)
        material = self._material(rule)
        document = self._document(rule)
        registered = self._ingestion_repo.find_registered_source_by_url(
            document.url
        )
        if registered is None:
            raise EntityNotFoundError("RegisteredSource", document.url)
        judge = self._judge()
        # Jev judges a page's words, which seldom say the program is a
        # drop-off site; the registration does (D67).
        at_site = (
            registered.drop_off
            and correction.disposition is Disposition.DROPOFF
        )
        proposal = verify_correction(
            judge,
            document.source_text,
            RuleProposal(
                material=material.canonical_name,
                material_slug=material.slug,
                source_wording=material.canonical_name,
                stated_support=correction.stated_support,
                accepted_status=correction.accepted_status,
                disposition=(
                    Disposition.CURBSIDE_RECYCLE
                    if at_site
                    else correction.disposition
                ),
                steps=self._steps(rule, correction),
                effective_from=correction.effective_from,
                qualifier=correction.qualifier,
                replaces_rule_id=rule.id,
            ),
            source_title=document.title,
            quoted=[
                (self._material(live).canonical_name, live.source_quote)
                for live in self._rule_repo.find_for_jurisdiction(
                    rule.jurisdiction_id
                )
                if live.source_document_id == document.id
            ],
        )
        if at_site:
            proposal = dataclasses.replace(
                proposal, disposition=correction.disposition
            )
        batch = IngestionBatch.correction(
            id=self._ingestion_repo.next_batch_id(),
            registered_source_id=registered.id,
            rule=proposal,
            model_id=judge.model,
            at=self._clock(),
        )
        self._ingestion_repo.save_batch(batch)
        logger.info(
            "change_rule: proposed correction batch=%s replaces=%s state=%s",
            batch.id,
            rule_id,
            proposal.state,
        )
        return batch

    def _steps(
        self, rule: Rule, correction: RuleCorrection
    ) -> tuple[ProposedStep, ...]:
        """The corrected steps; one the live rule has from another page
        keeps that page (D66)."""
        borrowed = {
            s.step: page.url
            for s in rule.step_sources
            if (page := self._source_repo.find_by_id(s.source_document_id))
        }
        return tuple(
            ProposedStep(s, s, source_url=borrowed[s])
            if s in borrowed
            else ProposedStep(s)
            for s in correction.steps
        )

    def _current(self, rule_id: RuleId) -> Rule:
        rule = self._rule_repo.find_by_id(rule_id)
        if rule is None:
            raise EntityNotFoundError("Rule", str(rule_id))
        if rule.superseded_by is not None or rule.retired_at is not None:
            raise RuleNotCurrentError(str(rule_id))
        return rule

    def _material(self, rule: Rule) -> Material:
        material = self._material_repo.find_by_id(rule.material_id)
        if material is None:
            raise EntityNotFoundError("Material", str(rule.material_id))
        return material

    def _document(self, rule: Rule) -> SourceDocument:
        document = self._source_repo.find_by_id(rule.source_document_id)
        if document is None:
            raise EntityNotFoundError(
                "SourceDocument", str(rule.source_document_id)
            )
        return document

    def _live(self, place: Jurisdiction) -> LiveRules:
        rules = [
            LiveRule(
                rule=rule,
                material=self._material(rule),
                source_url=self._document(rule).url,
            )
            for rule in self._rule_repo.find_for_jurisdiction(place.id)
        ]
        rules.sort(
            key=lambda r: (r.material.canonical_name, r.rule.qualifier or "")
        )
        return LiveRules(place=place, rules=rules)
