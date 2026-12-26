"""0011 place help link -- every place's own help page (D59, D63).

- `jurisdictions.help_url`: added nullable, set for each stored place to
  the URL of its own source document with the lowest `authority_level`,
  then the earliest `fetched_at`, else its registered source's URL, then
  made `NOT NULL`. A place with neither stops the upgrade, naming its
  slug, and the transaction leaves the schema unchanged (TR-10).
- `answer_no_evaluation_reason` gains `status_not_stated`: the old answer
  path now refuses an unknown-status rule with it (D69), and its audit
  record must be able to store it.

The downgrade drops the column (INV-OPS-003). Postgres cannot remove an
enum value, so the added reason stays, as in 0003.

Revision ID: 0011_place_help_link
Revises: 0010_discovery_candidates
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision = "0011_place_help_link"
down_revision = "0010_discovery_candidates"
branch_labels = None
depends_on = None

_BACKFILL = """
UPDATE jurisdictions AS j
SET help_url = COALESCE(
    (
        SELECT d.url FROM source_documents AS d
        WHERE d.jurisdiction_id = j.id
        ORDER BY d.authority_level, d.fetched_at, d.url
        LIMIT 1
    ),
    (
        SELECT r.url FROM registered_sources AS r
        WHERE r.jurisdiction_id = j.id
        ORDER BY r.created_at, r.url
        LIMIT 1
    )
)
"""


def upgrade() -> None:
    op.execute(
        "ALTER TYPE answer_no_evaluation_reason"
        + " ADD VALUE IF NOT EXISTS 'status_not_stated'"
    )
    op.add_column(
        "jurisdictions", sa.Column("help_url", sa.Text(), nullable=True)
    )
    op.execute(_BACKFILL)
    unlinked = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT slug FROM jurisdictions WHERE help_url IS NULL"
                + " ORDER BY slug"
            )
        )
        .scalars()
        .all()
    )
    if unlinked:
        raise RuntimeError(
            "no source document or registered source gives a help link"
            + f" for: {', '.join(unlinked)}; add one, then upgrade again"
        )
    op.alter_column("jurisdictions", "help_url", nullable=False)


def downgrade() -> None:
    op.drop_column("jurisdictions", "help_url")
