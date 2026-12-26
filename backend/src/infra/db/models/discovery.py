"""ORM model for the source candidates discovery found (D4).

Nothing here is read by the request path or by extraction: a candidate
becomes a registered source only through approval (AC-97, AC-100).
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.db.models.base import Base


class DiscoveryCandidateORM(Base):
    __tablename__: str = "discovery_candidates"
    __table_args__: tuple[CheckConstraint | UniqueConstraint, ...] = (
        UniqueConstraint("jurisdiction_id", "url"),
        CheckConstraint(
            "state IN ('listed', 'refused', 'approved')",
            name="ck_discovery_candidates_state",
        ),
        CheckConstraint(
            "layer IN ('state', 'local')", name="ck_discovery_candidates_layer"
        ),
        CheckConstraint(
            "domain_class IN ('gov', 'hauler', 'news', 'other')",
            name="ck_discovery_candidates_domain_class",
        ),
        CheckConstraint(
            "(state = 'refused') = (refusal IS NOT NULL)"
            + " AND (state = 'refused') = (official IS NULL)"
            + " AND (official IS NULL) = (layer IS NULL)"
            + " AND (layer IS NULL) = (domain_class IS NULL)",
            name="ck_discovery_candidates_refused_unsorted",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    # Keeps the order candidates were found in.
    seq: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), nullable=False, unique=True
    )
    jurisdiction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jurisdictions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String, nullable=False)
    official: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    layer: Mapped[str | None] = mapped_column(String, nullable=True)
    domain_class: Mapped[str | None] = mapped_column(String, nullable=True)
    refusal: Mapped[str | None] = mapped_column(Text, nullable=True)
    found_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
