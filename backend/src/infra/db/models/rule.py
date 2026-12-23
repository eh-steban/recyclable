"""SQLAlchemy ORM model for recycling rules."""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.db.models.base import Base

_DISPOSITIONS = (
    "('curbside_recycle', 'dropoff', 'compost', 'landfill', "
    "'hazardous_waste', 'donate', 'unknown')"
)
_ACCEPTED_STATUSES = "('accepted', 'rejected', 'conditional', 'unknown')"
_CONFIDENCES = "('high', 'medium', 'low')"


class RuleORM(Base):
    __tablename__: str = "rules"
    __table_args__: tuple[CheckConstraint | Index, ...] = (
        CheckConstraint(
            f"disposition IN {_DISPOSITIONS}", name="ck_rules_disposition"
        ),
        CheckConstraint(
            f"accepted_status IN {_ACCEPTED_STATUSES}",
            name="ck_rules_accepted_status",
        ),
        CheckConstraint(
            f"confidence IN {_CONFIDENCES}", name="ck_rules_confidence"
        ),
        # One current rule per (jurisdiction, material, qualifier,
        # effective_from), a missing qualifier or date counting as one
        # value (INV-DATA-002, D43). Replaced and retired rules are
        # exempt (TR-18).
        Index(
            "uq_rules_current_per_key",
            "jurisdiction_id",
            "material_id",
            "qualifier",
            "effective_from",
            unique=True,
            postgresql_where=text(
                "superseded_by IS NULL AND retired_at IS NULL"
            ),
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    jurisdiction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jurisdictions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    material_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("materials.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    disposition: Mapped[str] = mapped_column(String, nullable=False)
    accepted_status: Mapped[str] = mapped_column(String, nullable=False)
    preparation_steps: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, server_default=text("ARRAY[]::text[]")
    )
    # [{"step", "source_document_id"}]: the steps quoted from another page.
    step_sources: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    exceptions: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, server_default=text("ARRAY[]::text[]")
    )
    warnings: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, server_default=text("ARRAY[]::text[]")
    )
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("source_documents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_quote: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[str] = mapped_column(
        String, nullable=False, server_default=text("'high'")
    )
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    qualifier: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Deferred, so `replace` can point the old row at the new one before
    # the new row is inserted.
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "rules.id",
            ondelete="RESTRICT",
            deferrable=True,
            initially="DEFERRED",
        ),
        nullable=True,
    )
    # Set when the owner retires the rule; it is kept and not current.
    retired_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The rule proposal approval wrote this rule from; None only on a
    # hand-seeded rule (INV-DATA-001).
    extraction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("rule_proposals.id", ondelete="RESTRICT"),
        nullable=True,
    )
