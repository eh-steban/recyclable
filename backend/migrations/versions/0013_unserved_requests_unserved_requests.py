"""0013 unserved requests -- requests the lookup did not serve (D66).

- `unserved_requests`: the item text, the city or ZIP, the reason and the
  time; no column names the caller (AC-48, AC-49). Indexed on
  `requested_at` for the 90-day purge (AC-50).

Additive; the downgrade drops the table (INV-OPS-003).

Revision ID: 0013_unserved_requests
Revises: 0012_analogy_alias_mark
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision = "0013_unserved_requests"
down_revision = "0012_analogy_alias_mark"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _ = op.create_table(
        "unserved_requests",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=True), nullable=False
        ),
        sa.Column("item", sa.String(), nullable=False),
        sa.Column("location", sa.String(), nullable=True),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "reason IN ('unknown_item', 'uncovered_item',"
            + " 'unsupported_location', 'uncovered_qualifier',"
            + " 'status_not_stated', 'incomplete_answer', 'partly_unserved')",
            name="ck_unserved_requests_reason",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_unserved_requests_requested_at",
        "unserved_requests",
        ["requested_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_unserved_requests_requested_at", table_name="unserved_requests"
    )
    op.drop_table("unserved_requests")
