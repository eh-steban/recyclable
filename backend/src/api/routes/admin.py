"""Admin batch-review routes -- thin HTTP adapters for the review use cases.

Mounted only when ADMIN_ENABLED is set (INV-AUTH-003, INV-AUTH-001,
D16); see `src.main.create_app`. Routes per
private/specs/contracts/ingestion-report.md. A refused step raises
AdminRequestError, so the request's session rolls back before the error
body is sent.
"""

import logging
import uuid
from collections.abc import Callable

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from src.api.deps import get_read_batches, get_review_batch
from src.api.schemas.admin import (
    AdminErrorWire,
    BatchDetailWire,
    BatchListWire,
)
from src.application.mappers.batch_to_wire import (
    batch_detail_to_wire,
    batch_summary_to_wire,
)
from src.application.read_batches import ReadBatches
from src.application.review_batch import ReviewBatch
from src.domain.exceptions import ApprovalConflictError, EntityNotFoundError
from src.domain.ingestion.proposals import (
    AliasNotRejectedError,
    BatchStateError,
    BatchWrongStateError,
    IngestionBatch,
    IngestionBatchId,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])


class AdminRequestError(Exception):
    """A review step refused; rendered as the contract's error body."""

    status: int
    code: str
    detail: str | None

    def __init__(self, status: int, code: str, detail: str | None = None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.detail = detail


def admin_error_response(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AdminRequestError)
    body = AdminErrorWire.model_validate(
        {"error": exc.code, "detail": exc.detail}
    )
    return JSONResponse(
        status_code=exc.status, content=body.model_dump(exclude_none=True)
    )


_ERRORS: dict[int | str, dict[str, object]] = {
    404: {"model": AdminErrorWire, "description": "not_found"},
    409: {
        "model": AdminErrorWire,
        "description": (
            "batch_wrong_state, run_not_finished, alias_not_rejected or"
            + " approval_conflict"
        ),
    },
}


def _not_found(batch_id: uuid.UUID) -> AdminRequestError:
    return AdminRequestError(404, "not_found", f"no batch {batch_id}")


def _step(
    batch_id: uuid.UUID,
    reader: ReadBatches,
    step: Callable[[IngestionBatchId], IngestionBatch],
) -> BatchDetailWire:
    """Run one review step and return the batch as it now stands."""
    try:
        _ = step(IngestionBatchId(batch_id))
    except EntityNotFoundError as exc:
        raise AdminRequestError(404, "not_found", str(exc)) from exc
    except BatchWrongStateError as exc:
        raise AdminRequestError(409, "batch_wrong_state", str(exc)) from exc
    except BatchStateError as exc:
        raise AdminRequestError(409, "run_not_finished", str(exc)) from exc
    except AliasNotRejectedError as exc:
        raise AdminRequestError(409, "alias_not_rejected", str(exc)) from exc
    except ApprovalConflictError as exc:
        logger.warning(
            "admin: approval refused batch=%s reason=%s", batch_id, exc
        )
        raise AdminRequestError(409, "approval_conflict", str(exc)) from exc
    review = reader.get(IngestionBatchId(batch_id))
    if review is None:
        raise _not_found(batch_id)
    return batch_detail_to_wire(review)


@router.get("/batches", response_model=BatchListWire)
def list_batches(
    reader: ReadBatches = Depends(get_read_batches),
) -> BatchListWire:
    return BatchListWire(
        batches=[batch_summary_to_wire(review) for review in reader.all()]
    )


@router.get(
    "/batches/{batch_id}", response_model=BatchDetailWire, responses=_ERRORS
)
def get_batch(
    batch_id: uuid.UUID,
    reader: ReadBatches = Depends(get_read_batches),
) -> BatchDetailWire:
    review = reader.get(IngestionBatchId(batch_id))
    if review is None:
        raise _not_found(batch_id)
    return batch_detail_to_wire(review)


@router.post(
    "/batches/{batch_id}/approve",
    response_model=BatchDetailWire,
    responses=_ERRORS,
)
def approve_batch(
    batch_id: uuid.UUID,
    review: ReviewBatch = Depends(get_review_batch),
    reader: ReadBatches = Depends(get_read_batches),
) -> BatchDetailWire:
    logger.info("admin: approve batch=%s", batch_id)
    return _step(batch_id, reader, review.approve)


@router.post(
    "/batches/{batch_id}/rules/{rule_id}/reject",
    response_model=BatchDetailWire,
    responses=_ERRORS,
)
def reject_rule(
    batch_id: uuid.UUID,
    rule_id: uuid.UUID,
    review: ReviewBatch = Depends(get_review_batch),
    reader: ReadBatches = Depends(get_read_batches),
) -> BatchDetailWire:
    logger.info("admin: reject rule=%s batch=%s", rule_id, batch_id)
    return _step(batch_id, reader, lambda b: review.reject_rule(b, rule_id))


@router.post(
    "/batches/{batch_id}/aliases/{alias_id}/reject",
    response_model=BatchDetailWire,
    responses=_ERRORS,
)
def reject_alias(
    batch_id: uuid.UUID,
    alias_id: uuid.UUID,
    review: ReviewBatch = Depends(get_review_batch),
    reader: ReadBatches = Depends(get_read_batches),
) -> BatchDetailWire:
    logger.info("admin: reject alias=%s batch=%s", alias_id, batch_id)
    return _step(batch_id, reader, lambda b: review.reject_alias(b, alias_id))


@router.post(
    "/batches/{batch_id}/aliases/{alias_id}/approve",
    response_model=BatchDetailWire,
    responses=_ERRORS,
)
def approve_alias(
    batch_id: uuid.UUID,
    alias_id: uuid.UUID,
    review: ReviewBatch = Depends(get_review_batch),
    reader: ReadBatches = Depends(get_read_batches),
) -> BatchDetailWire:
    logger.info("admin: approve alias=%s batch=%s alone", alias_id, batch_id)
    return _step(batch_id, reader, lambda b: review.approve_alias(b, alias_id))
