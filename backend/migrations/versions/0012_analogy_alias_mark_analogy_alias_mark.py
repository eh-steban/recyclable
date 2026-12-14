"""0012 analogy alias mark -- an alias the owner approved as an analogy (D72).

- `material_aliases.analogy`: boolean, `NOT NULL`, server default false,
  so every alias stored before reads unmarked.

The downgrade drops the column (INV-OPS-003).

Revision ID: 0012_analogy_alias_mark
Revises: 0011_place_help_link
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision = "0012_analogy_alias_mark"
down_revision = "0011_place_help_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "material_aliases",
        sa.Column(
            "analogy", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column("material_aliases", "analogy")
