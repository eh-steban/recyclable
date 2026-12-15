"""Wire schemas for SEO page endpoints.

Shapes per private/specs/contracts/jurisdiction-page.md.
"""

from typing import Literal

from pydantic import BaseModel

from src.api.schemas.common import CitationWire
from src.api.schemas.item_answer import LayerWire
from src.domain.retrieval.layered_answer import AnswerStatus, Layer

# ---------------------------------------------------------------------------
# Shared types
# ---------------------------------------------------------------------------


class JurisdictionWire(BaseModel):
    """Jurisdiction shape for SEO pages.

    Richer than JurisdictionRefWire from answer.md: includes slug for
    in-page link construction.
    """

    id: str
    name: str
    slug: str


# ---------------------------------------------------------------------------
# JurisdictionPage
# ---------------------------------------------------------------------------


class MaterialSummaryWire(BaseModel):
    """List element in JurisdictionPage.materials."""

    id: str
    slug: str
    canonical_name: str
    accepted_status: str  # 'accepted' | 'rejected' | 'conditional' | 'unknown'
    needs_preparation: bool
    citation: CitationWire
    # The layered answer's status; "unknown" when it is refused.
    status: AnswerStatus | Literal["unknown"]
    deciding_layer: Layer | None


class JurisdictionPageWire(BaseModel):
    """Response body for GET /pages/jurisdiction/{slug}."""

    jurisdiction: JurisdictionWire
    materials: list[MaterialSummaryWire]


# ---------------------------------------------------------------------------
# MaterialPage
# ---------------------------------------------------------------------------


class MaterialDetailWire(BaseModel):
    """Material identity block for the material page."""

    id: str
    slug: str
    canonical_name: str


class RuleWire(BaseModel):
    """Rule block for the material page.

    Shaped to the page's use case, not to the full rules row.
    """

    disposition: str
    accepted_status: str
    preparation_steps: list[str]
    exceptions: list[str]
    warnings: list[str]


class MaterialPageWire(BaseModel):
    """Response body for GET /pages/jurisdiction/{j}/material/{m}."""

    jurisdiction: JurisdictionWire
    material: MaterialDetailWire
    rule: RuleWire
    citations: list[CitationWire]
    # The layered answer's status, as on the row; "unknown" when refused.
    status: AnswerStatus | Literal["unknown"]
    deciding_layer: Layer | None
    # Empty when the layered answer is refused.
    layers: list[LayerWire]
