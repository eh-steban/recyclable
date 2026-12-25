import logging

from sqlalchemy import delete, exists, or_, select, update
from sqlalchemy.orm import Session

from src.infra.db.models import (
    CatchAllLineORM,
    IngestionBatchORM,
    JurisdictionORM,
    MaterialAliasORM,
    MaterialORM,
    RegisteredSourceORM,
    RuleORM,
    RuleProposalORM,
    SourceDocumentORM,
    SourceTextVersionORM,
)

logger = logging.getLogger(__name__)

# Deleting a batch deletes its proposals, by cascade.
_CHILDREN_FIRST = (
    MaterialAliasORM,
    CatchAllLineORM,
    RuleORM,
    IngestionBatchORM,
    RegisteredSourceORM,
    SourceTextVersionORM,
    SourceDocumentORM,
    MaterialORM,
    JurisdictionORM,
)


def holds_review_history(session: Session) -> bool:
    """Whether a rule was replaced or retired here. An export holds current
    rules only, so a database filled from one never has such a rule."""
    return bool(
        session.scalar(
            select(
                exists().where(
                    or_(
                        RuleORM.superseded_by.is_not(None),
                        RuleORM.retired_at.is_not(None),
                    )
                )
            )
        )
    )


def clear_approved_data(session: Session) -> None:
    """Runs in the caller's transaction, so requests keep reading the old
    rows until it commits."""
    # A rule and a proposal can refer to each other, and a place or material
    # to its parent, so no delete order alone would do.
    _ = session.execute(update(RuleProposalORM).values(replaces_rule_id=None))
    _ = session.execute(update(MaterialORM).values(parent_id=None))
    _ = session.execute(update(JurisdictionORM).values(parent_id=None))
    for table in _CHILDREN_FIRST:
        _ = session.execute(delete(table))
    logger.info("clear_approved_data: cleared")
