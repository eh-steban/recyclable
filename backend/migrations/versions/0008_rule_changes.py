"""0008 rule changes -- retiring a rule, and the owner's corrections.

- `rules.retired_at`: when the owner retired the rule; a retired rule is
  kept and is not current (INV-AUTH-002).
- The current-rule index covers only rows neither replaced nor retired,
  so a retired rule's key is free (TR-18, INV-DATA-002).
- `ingestion_batches.origin` gains `correction`: one owner-corrected
  rule, named by the source of the rule it replaces.

Additive; the downgrade drops the column and restores 0007's index and
origins (INV-OPS-003).

Revision ID: 0008_rule_changes
Revises: 0007_batch_approval
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision = "0008_rule_changes"
down_revision = "0007_batch_approval"
branch_labels = None
depends_on = None

_INDEX = "uq_rules_current_per_key"
_ORIGIN = "ck_ingestion_batches_origin"
_SOURCE_ORIGIN = "ck_ingestion_batches_source_origin"


def _current_rule_index(predicate: str) -> None:
    op.drop_index(_INDEX, table_name="rules")
    op.create_index(
        _INDEX,
        "rules",
        ["jurisdiction_id", "material_id", "qualifier", "effective_from"],
        unique=True,
        postgresql_where=sa.text(predicate),
        postgresql_nulls_not_distinct=True,
    )


def _origins(origins: str, with_source: str) -> None:
    op.drop_constraint(_ORIGIN, "ingestion_batches", type_="check")
    op.drop_constraint(_SOURCE_ORIGIN, "ingestion_batches", type_="check")
    op.create_check_constraint(
        _ORIGIN, "ingestion_batches", f"origin IN ({origins})"
    )
    op.create_check_constraint(
        _SOURCE_ORIGIN,
        "ingestion_batches",
        f"({with_source}) = (registered_source_id IS NOT NULL)",
    )


def upgrade() -> None:
    op.add_column(
        "rules",
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
    )
    _current_rule_index("superseded_by IS NULL AND retired_at IS NULL")
    _origins(
        "'source', 'demand', 'correction'",
        "origin IN ('source', 'correction')",
    )


def downgrade() -> None:
    _origins("'source', 'demand'", "origin = 'source'")
    _current_rule_index("superseded_by IS NULL")
    op.drop_column("rules", "retired_at")
