"""GetJurisdictionPage use case -- SEO landing page for a jurisdiction.

Composes Jurisdiction, Material, Rule, and Source via their repo ports.
Shaped to the page use case per integrating-bounded-contexts.md Principle 4.
Superseded rules (superseded_by IS NOT NULL) are excluded (INV-AUTH-002).

MaterialSummary selection, one row per material holding a current rule:
  - accepted_status taken from the rule the material page shows.
  - needs_preparation: True when that rule's preparation_steps is non-empty.
  - citation: lowest-authority-level SourceDocument row that backs the rule
    (per jurisdiction-page.md § MaterialSummary). When no source found,
    uses an empty CitationWire.
  - status and deciding_layer: from the layered answer `check_item` gives
    (D15, INV-PROD-003).
"""

import logging
from collections.abc import Callable
from datetime import date
from typing import final

from src.api.schemas.common import CitationWire
from src.api.schemas.jurisdiction_page import (
    JurisdictionPageWire,
    JurisdictionWire,
    MaterialSummaryWire,
)
from src.application.look_up_item import LayerReads
from src.application.page_answer import PageReads, build_page_answer
from src.domain.knowledge_base.catch_all_repo import CatchAllRepo
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo
from src.domain.knowledge_base.material_normalizer import MaterialNormalizer
from src.domain.knowledge_base.material_repo import MaterialRepo
from src.domain.knowledge_base.rule_repo import RuleRepo
from src.domain.knowledge_base.source_repo import SourceRepo
from src.domain.retrieval.layered_answer import LayeredAnswer

logger = logging.getLogger(__name__)


@final
class GetJurisdictionPage:
    """Fetch and compose the SEO jurisdiction landing page."""

    def __init__(  # one finder port per stored aggregate the page reads
        self,
        *,
        jurisdiction_repo: JurisdictionRepo,
        material_repo: MaterialRepo,
        rule_repo: RuleRepo,
        source_repo: SourceRepo,
        catch_all_repo: CatchAllRepo,
        material_normalizer: MaterialNormalizer,
        today: Callable[[], date],
    ) -> None:
        self._jurisdiction_repo = jurisdiction_repo
        self._material_repo = material_repo
        self._rule_repo = rule_repo
        self._source_repo = source_repo
        self._today = today
        self._reads = PageReads(
            places=jurisdiction_repo,
            layers=LayerReads(
                rules=rule_repo,
                sources=source_repo,
                catch_alls=catch_all_repo,
            ),
            normalizer=material_normalizer,
        )

    def execute(self, slug: str) -> JurisdictionPageWire | None:
        """Return the jurisdiction page or None when slug not found."""
        jurisdiction = self._jurisdiction_repo.find_by_slug(slug)
        if jurisdiction is None:
            logger.info("GetJurisdictionPage: slug=%r not found", slug)
            return None

        # Fetch all active rules for this jurisdiction (INV-AUTH-002:
        # find_for_jurisdiction returns only superseded_by IS NULL).
        rules = self._rule_repo.find_for_jurisdiction(jurisdiction.id)
        logger.debug(
            "GetJurisdictionPage: jid=%s active_rules=%d",
            jurisdiction.id,
            len(rules),
        )

        today = self._today()
        materials: list[MaterialSummaryWire] = []
        for material_id in dict.fromkeys(r.material_id for r in rules):
            material = self._material_repo.find_by_id(material_id)
            if material is None:
                logger.warning(
                    "GetJurisdictionPage: missing material %s -- skipping",
                    material_id,
                )
                continue
            rule = self._rule_repo.find_for(jurisdiction.id, material_id)[0]

            source = self._source_repo.find_by_id(rule.source_document_id)
            if source is not None:
                citation = CitationWire(
                    title=source.title,
                    url=source.url,
                    quote=rule.source_quote[:200]
                    if rule.source_quote
                    else None,
                )
            else:
                citation = CitationWire(title="", url="", quote=None)

            answer = build_page_answer(
                jurisdiction, material, today, self._reads
            )
            refused = not isinstance(answer, LayeredAnswer)
            materials.append(
                MaterialSummaryWire(
                    id=str(material.id.value),
                    slug=material.slug,
                    canonical_name=material.canonical_name,
                    accepted_status=rule.accepted_status.value,
                    needs_preparation=bool(rule.preparation_steps),
                    citation=citation,
                    status="unknown" if refused else answer.status,
                    deciding_layer=None if refused else answer.deciding_layer,
                )
            )

        return JurisdictionPageWire(
            jurisdiction=JurisdictionWire(
                id=str(jurisdiction.id.value),
                name=jurisdiction.name,
                slug=jurisdiction.slug,
            ),
            materials=materials,
        )
