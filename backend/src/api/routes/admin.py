"""Admin batch-review routes -- thin HTTP adapters for the review use cases.

Mounted only when ADMIN_ENABLED is set (INV-AUTH-003, INV-AUTH-001,
D16); see `src.main.create_app`. Routes per
private/specs/contracts/ingestion-report.md. A refused step raises
AdminRequestError, so the request's session rolls back before the error
body is sent.
"""

import logging
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import Final
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from src.api.deps import (
    get_change_rule,
    get_read_batches,
    get_review_batch,
    get_review_candidates,
    get_review_places,
)
from src.api.schemas.admin import (
    AdminErrorWire,
    AliasApprovalWire,
    BatchApprovalWire,
    BatchDetailWire,
    BatchListWire,
    CandidateApprovalWire,
    CandidatesWire,
    LiveRulesWire,
    PlaceReviewRequestWire,
    PlacesWire,
    RuleCorrectionWire,
)
from src.application.change_rule import ChangeRule
from src.application.mappers.batch_to_wire import (
    batch_detail_to_wire,
    batch_summary_to_wire,
)
from src.application.mappers.candidates_to_wire import candidates_to_wire
from src.application.mappers.live_rules_to_wire import (
    correction_from_wire,
    live_rules_to_wire,
)
from src.application.mappers.places_to_wire import places_to_wire
from src.application.read_batches import ReadBatches
from src.application.review_batch import ReviewBatch
from src.application.review_candidates import (
    ApproveCandidateCommand,
    ReviewCandidates,
)
from src.application.review_places import ReviewPlaces
from src.domain.drop_off.review import (
    PlaceChangedError,
    PlaceNotListedError,
    PlaceReview,
    PlaceVerdict,
)
from src.domain.exceptions import (
    ApprovalConflictError,
    DuplicateAggregateError,
    EntityNotFoundError,
    RuleNotCurrentError,
    SourceDocumentPlaceConflictError,
    SourceLayerPlaceError,
)
from src.domain.ingestion.discovery import (
    CandidateNotListedError,
    SourceCandidateId,
)
from src.domain.ingestion.jev import JevUnavailable
from src.domain.ingestion.proposals import (
    AliasNotRejectedError,
    BatchStateError,
    BatchWrongStateError,
    IngestionBatch,
    IngestionBatchId,
    RuleNotPendingError,
)
from src.domain.ingestion.verification import CorrectionNotAnchoredError
from src.domain.knowledge_base.rule import RuleId

logger = logging.getLogger(__name__)

# This machine, by the names a browser or the frontend's container uses.
_LOCAL_HOSTS: Final = frozenset(
    {"localhost", "127.0.0.1", "::1", "app-backend"}
)


def _only_local(request: Request) -> None:
    """The admin routes have no login (INV-AUTH-003), and binding to loopback
    is not enough: a page the owner visits can rebind its own name to this
    machine, or post here from another origin."""
    origin = request.headers.get("origin")
    hosts = [request.url.hostname]
    if origin is not None:
        try:
            hosts.append(urlsplit(origin).hostname)
        except ValueError:
            hosts.append(None)
    if not _LOCAL_HOSTS.issuperset(hosts):
        raise HTTPException(status_code=403, detail="not_local")


router = APIRouter(
    prefix="/admin", tags=["admin"], dependencies=[Depends(_only_local)]
)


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
            "batch_wrong_state, run_not_finished, alias_not_rejected,"
            + " rule_not_pending, rule_not_current, approval_conflict,"
            + " candidate_not_listed, registration_refused or place_changed"
        ),
    },
    422: {"model": AdminErrorWire, "description": "invalid_registration"},
    503: {"model": AdminErrorWire, "description": "jev_unavailable"},
}


def _not_found(batch_id: uuid.UUID) -> AdminRequestError:
    return AdminRequestError(404, "not_found", f"no batch {batch_id}")


@contextmanager
def _refusals(subject: str) -> Generator[None]:
    """Render a refused step as its contract error."""
    try:
        yield
    except EntityNotFoundError as exc:
        raise AdminRequestError(404, "not_found", str(exc)) from exc
    except BatchWrongStateError as exc:
        raise AdminRequestError(409, "batch_wrong_state", str(exc)) from exc
    except BatchStateError as exc:
        raise AdminRequestError(409, "run_not_finished", str(exc)) from exc
    except AliasNotRejectedError as exc:
        raise AdminRequestError(409, "alias_not_rejected", str(exc)) from exc
    except RuleNotPendingError as exc:
        raise AdminRequestError(409, "rule_not_pending", str(exc)) from exc
    except RuleNotCurrentError as exc:
        raise AdminRequestError(409, "rule_not_current", str(exc)) from exc
    except ApprovalConflictError as exc:
        logger.warning("admin: approval refused %s reason=%s", subject, exc)
        raise AdminRequestError(409, "approval_conflict", str(exc)) from exc
    except DuplicateAggregateError as exc:
        logger.warning("admin: approval refused %s: %s", subject, exc)
        raise AdminRequestError(
            409,
            "approval_conflict",
            "another approval just added the same record",
        ) from exc
    except CorrectionNotAnchoredError as exc:
        raise AdminRequestError(422, "not_anchored", str(exc)) from exc
    except JevUnavailable as exc:
        logger.warning("admin: Jev unavailable %s: %s", subject, exc)
        raise AdminRequestError(503, "jev_unavailable", str(exc)) from exc
    except CandidateNotListedError as exc:
        raise AdminRequestError(409, "candidate_not_listed", str(exc)) from exc
    except (SourceDocumentPlaceConflictError, SourceLayerPlaceError) as exc:
        logger.warning("admin: registration refused %s: %s", subject, exc)
        raise AdminRequestError(409, "registration_refused", str(exc)) from exc


def _detail(batch_id: uuid.UUID, reader: ReadBatches) -> BatchDetailWire:
    review = reader.get(IngestionBatchId(batch_id))
    if review is None:
        raise _not_found(batch_id)
    return batch_detail_to_wire(review)


def _step(
    batch_id: uuid.UUID,
    reader: ReadBatches,
    step: Callable[[IngestionBatchId], IngestionBatch],
) -> BatchDetailWire:
    """Run one review step and return the batch as it now stands."""
    with _refusals(f"batch={batch_id}"):
        _ = step(IngestionBatchId(batch_id))
    return _detail(batch_id, reader)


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
    return _detail(batch_id, reader)


@router.post(
    "/batches/{batch_id}/approve",
    response_model=BatchDetailWire,
    responses=_ERRORS,
)
def approve_batch(
    batch_id: uuid.UUID,
    body: BatchApprovalWire | None = None,
    review: ReviewBatch = Depends(get_review_batch),
    reader: ReadBatches = Depends(get_read_batches),
) -> BatchDetailWire:
    analogies = body.analogies if body is not None else []
    logger.info(
        "admin: approve batch=%s analogies=%d", batch_id, len(analogies)
    )
    return _step(batch_id, reader, lambda b: review.approve(b, analogies))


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
    body: AliasApprovalWire | None = None,
    review: ReviewBatch = Depends(get_review_batch),
    reader: ReadBatches = Depends(get_read_batches),
) -> BatchDetailWire:
    analogy = body.analogy if body is not None else False
    logger.info(
        "admin: approve alias=%s batch=%s alone analogy=%s",
        alias_id,
        batch_id,
        analogy,
    )
    return _step(
        batch_id,
        reader,
        lambda b: review.approve_alias(b, alias_id, analogy=analogy),
    )


@router.post(
    "/batches/{batch_id}/rules/{rule_id}/approve",
    response_model=BatchDetailWire,
    responses=_ERRORS,
)
def approve_rule(
    batch_id: uuid.UUID,
    rule_id: uuid.UUID,
    review: ReviewBatch = Depends(get_review_batch),
    reader: ReadBatches = Depends(get_read_batches),
) -> BatchDetailWire:
    logger.info("admin: approve rule=%s batch=%s alone", rule_id, batch_id)
    return _step(batch_id, reader, lambda b: review.approve_rule(b, rule_id))


@router.get(
    "/jurisdictions/{jurisdiction_slug}/rules",
    response_model=LiveRulesWire,
    responses=_ERRORS,
)
def live_rules(
    jurisdiction_slug: str,
    change: ChangeRule = Depends(get_change_rule),
) -> LiveRulesWire:
    with _refusals(f"jurisdiction={jurisdiction_slug}"):
        return live_rules_to_wire(change.live_rules(jurisdiction_slug))


@router.post(
    "/rules/{rule_id}/retire",
    response_model=LiveRulesWire,
    responses=_ERRORS,
)
def retire_rule(
    rule_id: uuid.UUID,
    change: ChangeRule = Depends(get_change_rule),
) -> LiveRulesWire:
    logger.info("admin: retire rule=%s", rule_id)
    with _refusals(f"rule={rule_id}"):
        return live_rules_to_wire(change.retire(RuleId(rule_id)))


@router.post(
    "/rules/{rule_id}/corrections",
    response_model=BatchDetailWire,
    status_code=201,
    responses=_ERRORS,
)
def propose_correction(
    rule_id: uuid.UUID,
    body: RuleCorrectionWire,
    change: ChangeRule = Depends(get_change_rule),
    reader: ReadBatches = Depends(get_read_batches),
) -> BatchDetailWire:
    logger.info("admin: propose correction of rule=%s", rule_id)
    with _refusals(f"rule={rule_id}"):
        batch = change.propose_correction(
            RuleId(rule_id), correction_from_wire(body)
        )
    return _detail(batch.id.value, reader)


@router.get(
    "/jurisdictions/{jurisdiction_slug}/candidates",
    response_model=CandidatesWire,
    responses=_ERRORS,
)
def list_candidates(
    jurisdiction_slug: str,
    review: ReviewCandidates = Depends(get_review_candidates),
) -> CandidatesWire:
    with _refusals(f"jurisdiction={jurisdiction_slug}"):
        return candidates_to_wire(review.list(jurisdiction_slug))


@router.post(
    "/candidates/{candidate_id}/approve",
    response_model=CandidatesWire,
    responses=_ERRORS,
)
def approve_candidate(
    candidate_id: uuid.UUID,
    body: CandidateApprovalWire,
    review: ReviewCandidates = Depends(get_review_candidates),
) -> CandidatesWire:
    logger.info("admin: approve candidate=%s", candidate_id)
    command = ApproveCandidateCommand(
        candidate_id=SourceCandidateId(candidate_id),
        region=body.region,
        pages=body.pages,
        drop_off=body.drop_off,
        in_columns=body.in_columns,
    )
    with _refusals(f"candidate={candidate_id}"):
        try:
            approved = review.approve(command)
        except ValueError as exc:
            raise AdminRequestError(
                422, "invalid_registration", str(exc)
            ) from exc
        return candidates_to_wire(review.list_for(approved))


@router.get("/drop-off-places", response_model=PlacesWire)
def list_places(
    review: ReviewPlaces = Depends(get_review_places),
) -> PlacesWire:
    return places_to_wire(review.list())


@router.post(
    "/drop-off-places/review", response_model=PlacesWire, responses=_ERRORS
)
def review_place(
    body: PlaceReviewRequestWire,
    review: ReviewPlaces = Depends(get_review_places),
) -> PlacesWire:
    logger.info("admin: review place=%s verdict=%s", body.name, body.verdict)
    note = (body.note or "").strip() or None
    try:
        review.review(
            body.name, PlaceReview(PlaceVerdict(body.verdict), body.mark, note)
        )
    except PlaceNotListedError as exc:
        raise AdminRequestError(404, "not_found") from exc
    except PlaceChangedError as exc:
        raise AdminRequestError(409, "place_changed") from exc
    return places_to_wire(review.list())
