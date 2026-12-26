"""0018 drop-off lists -- the published list of drop-off places (D112).

- `drop_off_lists`: one row at most, the whole list as JSON. Only a hosted
  copy fills it; the local stack reads the owner's file.

The downgrade drops the table (INV-OPS-003); publishing fills it again.

Revision ID: 0018_drop_off_lists
Revises: 0017_source_in_columns
Create Date: 2026-12-26
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0018_drop_off_lists"
down_revision = "0017_source_in_columns"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _ = op.create_table(
        "drop_off_lists",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column(
            "content",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.CheckConstraint("id = 1", name="ck_drop_off_lists_one_row"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("drop_off_lists")
