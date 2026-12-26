"""ORM model for the unserved-request log (D66).

No column names the caller: a record holds the item text, the city,
state and ZIP, the reason and the time alone (AC-48, AC-49).
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Identity,
    Index,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.db.models.base import Base


class UnservedRequestORM(Base):
    __tablename__: str = "unserved_requests"
    __table_args__: tuple[CheckConstraint | Index, ...] = (
        CheckConstraint(
            "reason IN ('unknown_item', 'uncovered_item',"
            + " 'unsupported_location', 'uncovered_qualifier',"
            + " 'status_not_stated', 'incomplete_answer', 'partly_unserved')",
            name="ck_unserved_requests_reason",
        ),
        Index("ix_unserved_requests_requested_at", "requested_at"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    item: Mapped[str] = mapped_column(String, nullable=False)
    location: Mapped[str | None] = mapped_column(String, nullable=True)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
