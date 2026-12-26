"""0006 run waiting state -- a run may wait on Jev.

Widens the `ingestion_batches.run_state` check to allow `waiting`, the
state a run is saved in while Jev is unreachable (D5, D41). The
downgrade fails any run still waiting before it narrows the check back;
such a run holds no proposals, so nothing it wrote is lost
(INV-OPS-003).

Revision ID: 0006_run_waiting_state
Revises: 0005_ingestion_batches
Create Date: 2026-12-13
"""

from alembic import op

revision = "0006_run_waiting_state"
down_revision = "0005_ingestion_batches"
branch_labels = None
depends_on = None

_CHECK = "ck_ingestion_batches_run_state"


def upgrade() -> None:
    op.drop_constraint(_CHECK, "ingestion_batches", type_="check")
    op.create_check_constraint(
        _CHECK,
        "ingestion_batches",
        "run_state IN ('running', 'waiting', 'finished', 'failed')",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE ingestion_batches SET run_state = 'failed',"
        + " finished_at = coalesce(finished_at, now())"
        + " WHERE run_state = 'waiting'"
    )
    op.drop_constraint(_CHECK, "ingestion_batches", type_="check")
    op.create_check_constraint(
        _CHECK,
        "ingestion_batches",
        "run_state IN ('running', 'finished', 'failed')",
    )
