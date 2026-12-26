"""0009 place parents -- the place whose layer a place sits on.

- `jurisdictions.parent_id`: nullable, referencing `jurisdictions.id`;
  Colorado is Denver's parent layer (AC-92).

Additive; the downgrade drops the column (INV-OPS-003).

Revision ID: 0009_place_parents
Revises: 0008_rule_changes
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision = "0009_place_parents"
down_revision = "0008_rule_changes"
branch_labels = None
depends_on = None

_FK = "fk_jurisdictions_parent_id"


def upgrade() -> None:
    op.add_column(
        "jurisdictions", sa.Column("parent_id", sa.UUID(), nullable=True)
    )
    op.create_foreign_key(
        _FK,
        "jurisdictions",
        "jurisdictions",
        ["parent_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(_FK, "jurisdictions", type_="foreignkey")
    op.drop_column("jurisdictions", "parent_id")
