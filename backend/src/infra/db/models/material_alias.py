"""SQLAlchemy ORM model for material aliases."""

import uuid

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.db.models.base import Base


class MaterialAliasORM(Base):
    __tablename__: str = "material_aliases"
    __table_args__: tuple[UniqueConstraint, ...] = (
        UniqueConstraint(
            "material_id",
            "alias",
            name="uq_material_aliases_material_id_alias",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    material_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("materials.id", ondelete="RESTRICT"),
        nullable=False,
    )
    alias: Mapped[str] = mapped_column(String, nullable=False)
    weight: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    # The alias proposal approval wrote this alias from; None on a
    # hand-seeded alias.
    alias_proposal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("alias_proposals.id", ondelete="RESTRICT"),
        nullable=True,
    )
    # Set when the owner approved it as an analogy (D72).
    analogy: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
