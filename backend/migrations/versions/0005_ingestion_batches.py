"""0005 ingestion batches -- registered sources, batches and proposals.

Adds `registered_sources` (one row per address), `ingestion_batches`, the
rule, alias, parent-material and catch-all proposal tables, and a unique
index on `source_documents.url`. Additive only; the request path reads
none of the new tables (INV-OPS-003, INV-LLM-003).

Revision ID: 0005_ingestion_batches
Revises: 0004_pg_trgm_index
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005_ingestion_batches"
down_revision = "0004_pg_trgm_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _ = op.create_table(
        "registered_sources",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("jurisdiction_id", sa.UUID(), nullable=False),
        sa.Column("layer", sa.String(), nullable=False),
        sa.Column("region", sa.Text(), nullable=False),
        sa.Column("pages", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "layer IN ('state', 'local')", name="ck_registered_sources_layer"
        ),
        sa.ForeignKeyConstraint(
            ["jurisdiction_id"], ["jurisdictions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("url"),
    )
    _ = op.create_table(
        "ingestion_batches",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("registered_source_id", sa.UUID(), nullable=True),
        sa.Column("model_id", sa.String(), nullable=False),
        sa.Column("prompt_version", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("run_state", sa.String(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(origin = 'source') = (registered_source_id IS NOT NULL)",
            name="ck_ingestion_batches_source_origin",
        ),
        sa.CheckConstraint(
            "origin IN ('source', 'demand')", name="ck_ingestion_batches_origin"
        ),
        sa.CheckConstraint(
            "run_state IN ('running', 'finished', 'failed')",
            name="ck_ingestion_batches_run_state",
        ),
        sa.CheckConstraint(
            "state IN ('pending', 'approved', 'retired')",
            name="ck_ingestion_batches_state",
        ),
        sa.ForeignKeyConstraint(
            ["registered_source_id"],
            ["registered_sources.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ingestion_batches_source_state",
        "ingestion_batches",
        ["registered_source_id", "state"],
        unique=False,
    )
    _ = op.create_table(
        "alias_proposals",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("batch_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("material", sa.Text(), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "jev_read", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("state", sa.String(), nullable=False),
        sa.CheckConstraint(
            "state IN ('pending', 'jev_rejected', 'rejected', 'approved')",
            name="ck_alias_proposals_state",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"], ["ingestion_batches.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_alias_proposals_batch_id"),
        "alias_proposals",
        ["batch_id"],
        unique=False,
    )
    _ = op.create_table(
        "catch_all_proposals",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("batch_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("stated_support", sa.Text(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("state", sa.String(), nullable=False),
        sa.CheckConstraint(
            "state IN ('pending', 'rejected', 'approved')",
            name="ck_catch_all_proposals_state",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"], ["ingestion_batches.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_catch_all_proposals_batch_id"),
        "catch_all_proposals",
        ["batch_id"],
        unique=False,
    )
    _ = op.create_table(
        "parent_material_proposals",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("batch_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("children", sa.ARRAY(sa.Text()), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.CheckConstraint(
            "state IN ('pending', 'rejected', 'approved')",
            name="ck_parent_material_proposals_state",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"], ["ingestion_batches.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_parent_material_proposals_batch_id"),
        "parent_material_proposals",
        ["batch_id"],
        unique=False,
    )
    _ = op.create_table(
        "rule_proposals",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("batch_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("material", sa.Text(), nullable=False),
        sa.Column("qualifier", sa.Text(), nullable=True),
        sa.Column("source_wording", sa.Text(), nullable=False),
        sa.Column("stated_support", sa.Text(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("accepted_status", sa.String(), nullable=False),
        sa.Column("disposition", sa.String(), nullable=False),
        sa.Column(
            "steps",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column(
            "jev_read", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "jev_failures",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("replaces_rule_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "accepted_status IN"
            + " ('accepted', 'rejected', 'conditional', 'unknown')",
            name="ck_rule_proposals_accepted_status",
        ),
        sa.CheckConstraint(
            "disposition IN ('curbside_recycle', 'dropoff', 'compost',"
            + " 'landfill', 'hazardous_waste', 'donate', 'unknown')",
            name="ck_rule_proposals_disposition",
        ),
        sa.CheckConstraint(
            "state IN ('pending', 'failed', 'dropped', 'rejected', 'approved')",
            name="ck_rule_proposals_state",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"], ["ingestion_batches.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["replaces_rule_id"], ["rules.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_rule_proposals_batch_id"),
        "rule_proposals",
        ["batch_id"],
        unique=False,
    )
    op.create_index(
        "uq_source_documents_url", "source_documents", ["url"], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_source_documents_url", table_name="source_documents")
    op.drop_index(
        op.f("ix_rule_proposals_batch_id"), table_name="rule_proposals"
    )
    op.drop_table("rule_proposals")
    op.drop_index(
        op.f("ix_parent_material_proposals_batch_id"),
        table_name="parent_material_proposals",
    )
    op.drop_table("parent_material_proposals")
    op.drop_index(
        op.f("ix_catch_all_proposals_batch_id"),
        table_name="catch_all_proposals",
    )
    op.drop_table("catch_all_proposals")
    op.drop_index(
        op.f("ix_alias_proposals_batch_id"), table_name="alias_proposals"
    )
    op.drop_table("alias_proposals")
    op.drop_index(
        "ix_ingestion_batches_source_state", table_name="ingestion_batches"
    )
    op.drop_table("ingestion_batches")
    op.drop_table("registered_sources")
