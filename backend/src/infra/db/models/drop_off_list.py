"""ORM model for the published drop-off list (D112)."""

from sqlalchemy import CheckConstraint, SmallInteger
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.db.models.base import Base


class DropOffListORM(Base):
    __tablename__: str = "drop_off_lists"
    __table_args__: tuple[CheckConstraint, ...] = (
        CheckConstraint("id = 1", name="ck_drop_off_lists_one_row"),
    )

    id: Mapped[int] = mapped_column(
        SmallInteger, primary_key=True, autoincrement=False
    )
    content: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
