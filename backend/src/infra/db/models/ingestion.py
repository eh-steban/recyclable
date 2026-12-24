"""ORM models for registered sources, ingestion batches and proposals.

INV-LLM-003: extraction writes only these tables; nothing here is read by
the request path, which reads `rules` alone.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    ARRAY,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.db.models.base import Base


def _one_of(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({listed})"


_DISPOSITIONS = (
    "curbside_recycle",
    "dropoff",
    "compost",
    "landfill",
    "hazardous_waste",
    "donate",
    "unknown",
)
_ACCEPTED_STATUSES = ("accepted", "rejected", "conditional", "unknown")
_PROPOSAL_STATES = ("pending", "rejected", "approved")


def _id_column() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )


def _batch_column() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ingestion_batches.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


class RegisteredSourceORM(Base):
    __tablename__: str = "registered_sources"
    __table_args__: tuple[CheckConstraint, ...] = (
        CheckConstraint(
            _one_of("layer", ("state", "local")),
            name="ck_registered_sources_layer",
        ),
    )

    id: Mapped[uuid.UUID] = _id_column()
    url: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    jurisdiction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jurisdictions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    layer: Mapped[str] = mapped_column(String, nullable=False)
    region: Mapped[str] = mapped_column(Text, nullable=False)
    pages: Mapped[str | None] = mapped_column(String, nullable=True)
    drop_off: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    in_columns: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class IngestionBatchORM(Base):
    __tablename__: str = "ingestion_batches"
    __table_args__: tuple[CheckConstraint | Index, ...] = (
        CheckConstraint(
            _one_of("origin", ("source", "demand", "correction")),
            name="ck_ingestion_batches_origin",
        ),
        CheckConstraint(
            "(origin IN ('source', 'correction'))"
            + " = (registered_source_id IS NOT NULL)",
            name="ck_ingestion_batches_source_origin",
        ),
        CheckConstraint(
            _one_of("state", ("pending", "approved", "retired")),
            name="ck_ingestion_batches_state",
        ),
        CheckConstraint(
            _one_of("run_state", ("running", "waiting", "finished", "failed")),
            name="ck_ingestion_batches_run_state",
        ),
        Index(
            "ix_ingestion_batches_source_state",
            "registered_source_id",
            "state",
        ),
    )

    id: Mapped[uuid.UUID] = _id_column()
    origin: Mapped[str] = mapped_column(String, nullable=False)
    registered_source_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("registered_sources.id", ondelete="RESTRICT"),
        nullable=True,
    )
    model_id: Mapped[str] = mapped_column(String, nullable=False)
    prompt_version: Mapped[str] = mapped_column(String, nullable=False)
    state: Mapped[str] = mapped_column(String, nullable=False)
    run_state: Mapped[str] = mapped_column(String, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class RuleProposalORM(Base):
    __tablename__: str = "rule_proposals"
    __table_args__: tuple[CheckConstraint, ...] = (
        CheckConstraint(
            _one_of("disposition", _DISPOSITIONS),
            name="ck_rule_proposals_disposition",
        ),
        CheckConstraint(
            _one_of("accepted_status", _ACCEPTED_STATUSES),
            name="ck_rule_proposals_accepted_status",
        ),
        CheckConstraint(
            _one_of(
                "state",
                ("pending", "failed", "dropped", "rejected", "approved"),
            ),
            name="ck_rule_proposals_state",
        ),
    )

    id: Mapped[uuid.UUID] = _id_column()
    batch_id: Mapped[uuid.UUID] = _batch_column()
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    material: Mapped[str] = mapped_column(Text, nullable=False)
    qualifier: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_wording: Mapped[str] = mapped_column(Text, nullable=False)
    stated_support: Mapped[str] = mapped_column(Text, nullable=False)
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    accepted_status: Mapped[str] = mapped_column(String, nullable=False)
    disposition: Mapped[str] = mapped_column(String, nullable=False)
    # [{"stated_support": str, "quote": str | null, "kind": str}, ...]
    steps: Mapped[list[dict[str, str | None]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    state: Mapped[str] = mapped_column(String, nullable=False)
    jev_read: Mapped[dict[str, object] | None] = mapped_column(
        JSONB, nullable=True
    )
    jev_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    replaces_rule_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("rules.id", ondelete="RESTRICT"),
        nullable=True,
    )
    # The stored material the model linked the rule to (D36).
    material_slug: Mapped[str | None] = mapped_column(Text, nullable=True)


class AliasProposalORM(Base):
    __tablename__: str = "alias_proposals"
    __table_args__: tuple[CheckConstraint, ...] = (
        CheckConstraint(
            _one_of(
                "state", ("pending", "jev_rejected", "rejected", "approved")
            ),
            name="ck_alias_proposals_state",
        ),
    )

    id: Mapped[uuid.UUID] = _id_column()
    batch_id: Mapped[uuid.UUID] = _batch_column()
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    material: Mapped[str] = mapped_column(Text, nullable=False)
    alias: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    jev_read: Mapped[dict[str, object] | None] = mapped_column(
        JSONB, nullable=True
    )
    state: Mapped[str] = mapped_column(String, nullable=False)


class ParentMaterialProposalORM(Base):
    __tablename__: str = "parent_material_proposals"
    __table_args__: tuple[CheckConstraint, ...] = (
        CheckConstraint(
            _one_of("state", _PROPOSAL_STATES),
            name="ck_parent_material_proposals_state",
        ),
    )

    id: Mapped[uuid.UUID] = _id_column()
    batch_id: Mapped[uuid.UUID] = _batch_column()
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    children: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    state: Mapped[str] = mapped_column(String, nullable=False)


class CatchAllProposalORM(Base):
    __tablename__: str = "catch_all_proposals"
    __table_args__: tuple[CheckConstraint, ...] = (
        CheckConstraint(
            _one_of("state", _PROPOSAL_STATES),
            name="ck_catch_all_proposals_state",
        ),
    )

    id: Mapped[uuid.UUID] = _id_column()
    batch_id: Mapped[uuid.UUID] = _batch_column()
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    stated_support: Mapped[str] = mapped_column(Text, nullable=False)
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String, nullable=False)


class CatchAllLineORM(Base):
    """A source's approved catch-all line (D31, D34): one per source."""

    __tablename__: str = "catch_all_lines"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("catch_all_proposals.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("source_documents.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ingestion_batches.id", ondelete="RESTRICT"),
        nullable=False,
    )
