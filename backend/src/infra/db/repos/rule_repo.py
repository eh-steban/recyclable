"""Postgres implementation of the RuleRepo port."""

import logging
import uuid
from datetime import datetime

from sqlalchemy import String, and_, literal_column, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.domain.exceptions import RuleNotCurrentError
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import MaterialId
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Confidence,
    Disposition,
    Rule,
    RuleId,
    StepSource,
)
from src.domain.knowledge_base.source import SourceId
from src.domain.knowledge_base.words import words_of
from src.infra.db.models.rule import RuleORM
from src.infra.db.repos._exceptions import translate_repo_exceptions

logger = logging.getLogger(__name__)

# The current-rule predicate; it is also the current-rule index's (TR-18).
_CURRENT = (RuleORM.superseded_by.is_(None), RuleORM.retired_at.is_(None))

# Each table's rows as text, in id order, of the columns an answer reads;
# a source's text is left out, as it reaches no answer.
_FINGERPRINT = select(
    literal_column(
        """md5(ROW(
        (SELECT string_agg(r::text, ',' ORDER BY r.id) FROM rules r
            WHERE r.superseded_by IS NULL AND r.retired_at IS NULL),
        (SELECT string_agg(
            ROW(m.id, m.canonical_name, m.slug, m.parent_id)::text,
            ',' ORDER BY m.id) FROM materials m),
        (SELECT string_agg(
            ROW(a.id, a.material_id, a.alias, a.weight, a.analogy)::text,
            ',' ORDER BY a.id) FROM material_aliases a),
        (SELECT string_agg(c::text, ',' ORDER BY c.id) FROM catch_all_lines c),
        (SELECT string_agg(
            ROW(s.id, s.jurisdiction_id, s.url, s.title, s.authority_level,
                s.fetched_at, s.effective_date)::text,
            ',' ORDER BY s.id) FROM source_documents s),
        (SELECT string_agg(
            ROW(j.id, j.name, j.slug, j.type, j.parent_id, j.help_url)::text,
            ',' ORDER BY j.id) FROM jurisdictions j)
    )::text)""",
        String,
    )
)


def _step_sources_to_json(rule: Rule) -> list[dict[str, str]]:
    return [
        {"step": s.step, "source_document_id": str(s.source_document_id)}
        for s in rule.step_sources
    ]


class PgRuleRepo:
    _session: Session

    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------------
    # Port surface
    # ------------------------------------------------------------------

    def next_identity(self) -> RuleId:
        """Mint a fresh RuleId (application-generated UUID)."""
        return RuleId(uuid.uuid4())

    def save(self, rule: Rule) -> None:
        """Insert, or rewrite in place the current rule on the same
        (jurisdiction, material, qualifier, effective_from)."""
        logger.debug(
            "saving rule jurisdiction_id=%s material_id=%s",
            rule.jurisdiction_id,
            rule.material_id,
        )
        changing = {
            "disposition": rule.disposition.value,
            "accepted_status": rule.accepted_status.value,
            "preparation_steps": list(rule.preparation_steps),
            "step_sources": _step_sources_to_json(rule),
            "exceptions": list(rule.exceptions),
            "warnings": list(rule.warnings),
            "source_document_id": rule.source_document_id.value,
            "source_quote": rule.source_quote,
            "confidence": rule.confidence.value,
            "extraction_id": rule.extraction_id,
        }
        stmt = (
            insert(RuleORM)
            .values(self._row(rule))
            .on_conflict_do_update(
                index_elements=[
                    "jurisdiction_id",
                    "material_id",
                    "qualifier",
                    "effective_from",
                ],
                index_where=and_(*_CURRENT),
                set_=changing,
                # Only update when content actually changed.
                where=(
                    (RuleORM.disposition != rule.disposition.value)
                    | (RuleORM.accepted_status != rule.accepted_status.value)
                    | (RuleORM.source_quote != rule.source_quote)
                    | (
                        RuleORM.preparation_steps
                        != list(rule.preparation_steps)
                    )
                    | (RuleORM.step_sources != _step_sources_to_json(rule))
                    | (RuleORM.confidence != rule.confidence.value)
                    | (
                        RuleORM.source_document_id
                        != rule.source_document_id.value
                    )
                    | RuleORM.extraction_id.is_distinct_from(rule.extraction_id)
                ),
            )
        )
        with translate_repo_exceptions("Rule", str(rule.id)):
            _ = self._session.execute(stmt)

    def add(self, rule: Rule) -> None:
        logger.debug("add rule_id=%s", rule.id)
        with translate_repo_exceptions("Rule", str(rule.id)):
            _ = self._session.execute(insert(RuleORM).values(self._row(rule)))

    def replace(self, old_id: RuleId, new_rule: Rule) -> None:
        """Mark the old row first, which takes it out of the current-rule
        index, so the plain insert meets no conflict; the deferred
        `superseded_by` key lets the old row name the new one first."""
        logger.debug("replace rule old_id=%s new_id=%s", old_id, new_rule.id)
        with translate_repo_exceptions("Rule", str(new_rule.id)):
            marked = self._session.execute(
                update(RuleORM)
                .where(RuleORM.id == old_id.value, *_CURRENT)
                .values(superseded_by=new_rule.id.value)
                .returning(RuleORM.id)
            ).scalar_one_or_none()
            if marked is None:
                raise RuleNotCurrentError(str(old_id))
            _ = self._session.execute(
                insert(RuleORM).values(self._row(new_rule))
            )

    def retire(self, rule_id: RuleId, at: datetime) -> None:
        logger.debug("retire rule_id=%s", rule_id)
        with translate_repo_exceptions("Rule", str(rule_id)):
            marked = self._session.execute(
                update(RuleORM)
                .where(RuleORM.id == rule_id.value, *_CURRENT)
                .values(retired_at=at)
                .returning(RuleORM.id)
            ).scalar_one_or_none()
        if marked is None:
            raise RuleNotCurrentError(str(rule_id))

    def find_current(self) -> list[Rule]:
        logger.debug("find_current")
        rows = self._session.execute(
            select(RuleORM)
            .where(*_CURRENT)
            .order_by(RuleORM.jurisdiction_id, RuleORM.material_id)
        ).scalars()
        return [self._to_domain(row) for row in rows]

    def qualifier_words(self) -> frozenset[str]:
        logger.debug("qualifier_words")
        qualifiers = self._session.execute(
            select(RuleORM.qualifier)
            .where(*_CURRENT, RuleORM.qualifier.is_not(None))
            .distinct()
        ).scalars()
        return frozenset(
            word
            for qualifier in qualifiers
            if qualifier is not None
            for word in words_of(qualifier)
        )

    def current_fingerprint(self) -> str:
        logger.debug("current_fingerprint")
        return self._session.execute(_FINGERPRINT).scalar_one()

    def find_by_id(self, rule_id: RuleId) -> Rule | None:
        logger.debug("find_by_id rule_id=%s", rule_id)
        row = self._session.get(RuleORM, rule_id.value)
        if row is None:
            return None
        return self._to_domain(row)

    def find_for(
        self,
        jurisdiction_id: JurisdictionId,
        material_id: MaterialId,
    ) -> list[Rule]:
        """Return the active rule for an exact (jurisdiction, material) tuple.

        Filters: exact tuple match, current only (INV-AUTH-002).
        Orders by effective_from DESC NULLS LAST, then the unqualified rule
        before qualified ones (D43), then id, so the pick is stable; LIMIT 1.
        Returns an empty list when no active rule exists.
        No cross-jurisdiction or cross-material fallback (INV-PROD-002).
        """
        logger.debug(
            "find_for jurisdiction_id=%s material_id=%s",
            jurisdiction_id,
            material_id,
        )
        stmt = (
            select(RuleORM)
            .where(
                RuleORM.jurisdiction_id == jurisdiction_id.value,
                RuleORM.material_id == material_id.value,
                *_CURRENT,
            )
            .order_by(
                RuleORM.effective_from.desc().nullslast(),
                RuleORM.qualifier.asc().nullsfirst(),
                RuleORM.id,
            )
            .limit(1)
        )
        row = self._session.execute(stmt).scalar_one_or_none()
        if row is None:
            return []
        return [self._to_domain(row)]

    def find_all_for(
        self,
        jurisdiction_id: JurisdictionId,
        material_id: MaterialId,
    ) -> list[Rule]:
        logger.debug(
            "find_all_for jurisdiction_id=%s material_id=%s",
            jurisdiction_id,
            material_id,
        )
        stmt = (
            select(RuleORM)
            .where(
                RuleORM.jurisdiction_id == jurisdiction_id.value,
                RuleORM.material_id == material_id.value,
                *_CURRENT,
            )
            .order_by(
                RuleORM.effective_from.desc().nullslast(),
                RuleORM.qualifier.asc().nullsfirst(),
                RuleORM.id,
            )
        )
        rows = self._session.execute(stmt).scalars().all()
        return [self._to_domain(row) for row in rows]

    def find_for_jurisdiction(
        self, jurisdiction_id: JurisdictionId
    ) -> list[Rule]:
        """Return all active rules for a jurisdiction.

        Filters: jurisdiction match, current only (INV-AUTH-002).
        Orders by effective_from DESC NULLS LAST for deterministic output.
        Used by SEO page use cases to enumerate the active material set
        without iterating over all materials.
        """
        logger.debug(
            "find_for_jurisdiction jurisdiction_id=%s", jurisdiction_id
        )
        stmt = (
            select(RuleORM)
            .where(
                RuleORM.jurisdiction_id == jurisdiction_id.value,
                *_CURRENT,
            )
            .order_by(RuleORM.effective_from.desc().nullslast())
        )
        rows = self._session.execute(stmt).scalars().all()
        return [self._to_domain(row) for row in rows]

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _row(rule: Rule) -> dict[str, object]:
        return {
            "id": rule.id.value,
            "jurisdiction_id": rule.jurisdiction_id.value,
            "material_id": rule.material_id.value,
            "disposition": rule.disposition.value,
            "accepted_status": rule.accepted_status.value,
            "preparation_steps": list(rule.preparation_steps),
            "step_sources": _step_sources_to_json(rule),
            "exceptions": list(rule.exceptions),
            "warnings": list(rule.warnings),
            "source_document_id": rule.source_document_id.value,
            "source_quote": rule.source_quote,
            "confidence": rule.confidence.value,
            "effective_from": rule.effective_from,
            "qualifier": rule.qualifier,
            "superseded_by": (
                rule.superseded_by.value
                if rule.superseded_by is not None
                else None
            ),
            "extraction_id": rule.extraction_id,
            "retired_at": rule.retired_at,
        }

    @staticmethod
    def _to_domain(row: RuleORM) -> Rule:
        return Rule(
            id=RuleId(row.id),
            jurisdiction_id=JurisdictionId(row.jurisdiction_id),
            material_id=MaterialId(row.material_id),
            disposition=Disposition(row.disposition),
            accepted_status=AcceptedStatus(row.accepted_status),
            source_document_id=SourceId(row.source_document_id),
            source_quote=row.source_quote,
            preparation_steps=tuple(row.preparation_steps),
            step_sources=tuple(
                StepSource(
                    s["step"], SourceId(uuid.UUID(s["source_document_id"]))
                )
                for s in row.step_sources
            ),
            exceptions=tuple(row.exceptions),
            warnings=tuple(row.warnings),
            confidence=Confidence(row.confidence),
            effective_from=row.effective_from,
            qualifier=row.qualifier,
            superseded_by=(
                RuleId(row.superseded_by)
                if row.superseded_by is not None
                else None
            ),
            extraction_id=row.extraction_id,
            retired_at=row.retired_at,
        )
