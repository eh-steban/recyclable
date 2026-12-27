"""The page views -> wire (contract: jurisdiction-page.md)."""

from typing import Final

from src.api.mappers.item_answer_to_wire import layers_to_wire
from src.api.schemas.common import CitationWire
from src.api.schemas.jurisdiction_page import (
    JurisdictionPageWire,
    JurisdictionWire,
    MaterialDetailWire,
    MaterialPageWire,
    MaterialSummaryWire,
    RuleWire,
)
from src.application.get_jurisdiction_page import JurisdictionPage, MaterialRow
from src.application.get_material_page import MaterialPage
from src.domain.knowledge_base.jurisdiction import Jurisdiction
from src.domain.knowledge_base.rule import Rule
from src.domain.knowledge_base.source import SourceDocument
from src.domain.retrieval.layered_answer import LayeredAnswer

_QUOTE_CHARS: Final = 200


def jurisdiction_page_to_wire(page: JurisdictionPage) -> JurisdictionPageWire:
    return JurisdictionPageWire(
        jurisdiction=_jurisdiction(page.jurisdiction),
        materials=[_row(row) for row in page.materials],
    )


def material_page_to_wire(page: MaterialPage) -> MaterialPageWire:
    answer = page.answer if isinstance(page.answer, LayeredAnswer) else None
    return MaterialPageWire(
        jurisdiction=_jurisdiction(page.jurisdiction),
        material=MaterialDetailWire(
            id=str(page.material.id.value),
            slug=page.material.slug,
            canonical_name=page.material.canonical_name,
        ),
        rule=RuleWire(
            disposition=page.rule.disposition.value,
            accepted_status=page.rule.accepted_status.value,
            preparation_steps=list(page.rule.preparation_steps),
            exceptions=list(page.rule.exceptions),
            warnings=list(page.rule.warnings),
        ),
        citations=[_citation(page.source, page.rule)] if page.source else [],
        status=answer.status if answer else "unknown",
        deciding_layer=answer.deciding_layer if answer else None,
        layers=layers_to_wire(answer) if answer else [],
    )


def _row(row: MaterialRow) -> MaterialSummaryWire:
    answer = row.answer if isinstance(row.answer, LayeredAnswer) else None
    return MaterialSummaryWire(
        id=str(row.material.id.value),
        slug=row.material.slug,
        canonical_name=row.material.canonical_name,
        accepted_status=row.rule.accepted_status.value,
        needs_preparation=bool(row.rule.preparation_steps),
        citation=_citation(row.source, row.rule)
        if row.source
        else CitationWire(title="", url="", quote=None),
        status=answer.status if answer else "unknown",
        deciding_layer=answer.deciding_layer if answer else None,
    )


def _jurisdiction(place: Jurisdiction) -> JurisdictionWire:
    return JurisdictionWire(
        id=str(place.id.value), name=place.name, slug=place.slug
    )


def _citation(source: SourceDocument, rule: Rule) -> CitationWire:
    return CitationWire(
        title=source.title,
        url=source.url,
        quote=rule.source_quote[:_QUOTE_CHARS] if rule.source_quote else None,
    )
