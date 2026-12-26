"""0010 discovery candidates -- candidate source pages for a place (D4).

- `discovery_candidates`: one row per place and address, with its state
  (`listed`, `refused` or `approved`) and its sorting (official, layer,
  domain class), or, for a refused address, its refusal.

Additive; nothing on the request path reads it. The downgrade drops the
table (INV-OPS-003).

Revision ID: 0010_discovery_candidates
Revises: 0009_place_parents
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision = "0010_discovery_candidates"
down_revision = "0009_place_parents"
branch_labels = None
depends_on = None

_TABLE = "discovery_candidates"
_INDEX = "ix_discovery_candidates_jurisdiction_id"


def upgrade() -> None:
    _ = op.create_table(
        _TABLE,
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "seq", sa.BigInteger(), sa.Identity(always=True), nullable=False
        ),
        sa.Column("jurisdiction_id", sa.UUID(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("official", sa.Boolean(), nullable=True),
        sa.Column("layer", sa.String(), nullable=True),
        sa.Column("domain_class", sa.String(), nullable=True),
        sa.Column("refusal", sa.Text(), nullable=True),
        sa.Column("found_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(state = 'refused') = (refusal IS NOT NULL)"
            + " AND (state = 'refused') = (official IS NULL)"
            + " AND (official IS NULL) = (layer IS NULL)"
            + " AND (layer IS NULL) = (domain_class IS NULL)",
            name="ck_discovery_candidates_refused_unsorted",
        ),
        sa.CheckConstraint(
            "domain_class IN ('gov', 'hauler', 'news', 'other')",
            name="ck_discovery_candidates_domain_class",
        ),
        sa.CheckConstraint(
            "layer IN ('state', 'local')", name="ck_discovery_candidates_layer"
        ),
        sa.CheckConstraint(
            "state IN ('listed', 'refused', 'approved')",
            name="ck_discovery_candidates_state",
        ),
        sa.ForeignKeyConstraint(
            ["jurisdiction_id"], ["jurisdictions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("jurisdiction_id", "url"),
        sa.UniqueConstraint("seq"),
    )
    op.create_index(_INDEX, _TABLE, ["jurisdiction_id"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
    op.drop_table(_TABLE)
