"""0007 batch approval -- what approving a batch writes.

- `rules.extraction_id`: the rule proposal approval wrote the rule from,
  null on a hand-seeded rule (INV-DATA-001).
- `rules.superseded_by` becomes DEFERRABLE INITIALLY DEFERRED, so a
  replacement marks the old row before the new row exists.
- `rules.qualifier`: what tells apart two lines on one material, as "up
  to 5 gallons" and "over 5 gallons"; null when the source names none.
- The current-rule index gains `qualifier` and `effective_from`, a
  missing qualifier or date counting as one value (INV-DATA-002, D43).
- `rule_proposals.material_slug`: the stored material a rule is linked
  to (D36).
- `material_aliases.alias_proposal_id`: the alias proposal approval wrote
  the alias from, null on a hand-seeded alias.
- `catch_all_lines`: a source's approved catch-all line (D31, D34).
- `source_text_versions`: text a later reading of a source replaced
  (TR-25).

Additive; the downgrade drops what this adds, and restores the old index
and an immediate key (INV-OPS-003).

Revision ID: 0007_batch_approval
Revises: 0006_run_waiting_state
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from alembic import op

revision = "0007_batch_approval"
down_revision = "0006_run_waiting_state"
branch_labels = None
depends_on = None

_OLD_INDEX = "uq_rules_active_per_jurisdiction_material"
_NEW_INDEX = "uq_rules_current_per_key"
_SUPERSEDED_BY_FK = "fk_rules_superseded_by"
_EXTRACTION_FK = "fk_rules_extraction_id"
_ALIAS_PROPOSAL_FK = "fk_material_aliases_alias_proposal_id"


def _superseded_by_key(*, deferred: bool) -> None:
    op.drop_constraint(_SUPERSEDED_BY_FK, "rules", type_="foreignkey")
    op.create_foreign_key(
        _SUPERSEDED_BY_FK,
        "rules",
        "rules",
        ["superseded_by"],
        ["id"],
        ondelete="RESTRICT",
        deferrable=True if deferred else None,
        initially="DEFERRED" if deferred else None,
    )


def upgrade() -> None:
    _ = op.create_table(
        "source_text_versions",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("source_document_id", sa.UUID(), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("source_text_hash", sa.String(length=64), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_document_id"],
            ["source_documents.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_document_id",
            "source_text_hash",
            name="uq_source_text_versions_document_hash",
        ),
    )
    op.create_index(
        "ix_source_text_versions_source_document_id",
        "source_text_versions",
        ["source_document_id"],
    )
    _ = op.create_table(
        "catch_all_lines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("source_document_id", sa.UUID(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("batch_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["batch_id"], ["ingestion_batches.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["id"], ["catch_all_proposals.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id"],
            ["source_documents.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_document_id"),
    )
    op.add_column(
        "material_aliases",
        sa.Column("alias_proposal_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        _ALIAS_PROPOSAL_FK,
        "material_aliases",
        "alias_proposals",
        ["alias_proposal_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.add_column(
        "rule_proposals", sa.Column("material_slug", sa.Text(), nullable=True)
    )
    op.add_column("rules", sa.Column("extraction_id", sa.UUID(), nullable=True))
    op.add_column("rules", sa.Column("qualifier", sa.Text(), nullable=True))
    op.create_foreign_key(
        _EXTRACTION_FK,
        "rules",
        "rule_proposals",
        ["extraction_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.drop_index(_OLD_INDEX, table_name="rules")
    op.create_index(
        _NEW_INDEX,
        "rules",
        ["jurisdiction_id", "material_id", "qualifier", "effective_from"],
        unique=True,
        postgresql_where=sa.text("superseded_by IS NULL"),
        postgresql_nulls_not_distinct=True,
    )
    _superseded_by_key(deferred=True)


def downgrade() -> None:
    _superseded_by_key(deferred=False)
    op.drop_index(_NEW_INDEX, table_name="rules")
    op.create_index(
        _OLD_INDEX,
        "rules",
        ["jurisdiction_id", "material_id"],
        unique=True,
        postgresql_where=sa.text("superseded_by IS NULL"),
    )
    op.drop_column("rules", "qualifier")
    op.drop_constraint(_EXTRACTION_FK, "rules", type_="foreignkey")
    op.drop_column("rules", "extraction_id")
    op.drop_column("rule_proposals", "material_slug")
    op.drop_constraint(
        _ALIAS_PROPOSAL_FK, "material_aliases", type_="foreignkey"
    )
    op.drop_column("material_aliases", "alias_proposal_id")
    op.drop_table("catch_all_lines")
    op.drop_index(
        "ix_source_text_versions_source_document_id",
        table_name="source_text_versions",
    )
    op.drop_table("source_text_versions")
