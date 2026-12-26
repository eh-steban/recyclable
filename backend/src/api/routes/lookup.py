"""POST /lookup: the web ask page's lookup, answering as `check_item`
does (contract: item-answer.md § POST /lookup)."""

import logging

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from src.api.mcp.server import LookUpProvider
from src.api.schemas.common import ErrorEnvelope
from src.api.schemas.item_answer import (
    MAX_ITEM_LEN,
    MAX_LOCATION_LEN,
    MAX_PROVIDER_LEN,
    ItemAnswerWire,
    LookupRequest,
)
from src.application.mappers.item_answer_to_wire import item_answer_to_wire

logger = logging.getLogger(__name__)


def build_lookup_router(look_up: LookUpProvider) -> APIRouter:
    router = APIRouter()

    @router.post(
        "/lookup",
        response_model=ItemAnswerWire,
        responses={
            400: {
                "model": ErrorEnvelope,
                "description": (
                    "item_too_long, location_too_long or provider_too_long"
                ),
            },
            500: {"model": ErrorEnvelope, "description": "lookup_failed"},
        },
    )
    async def lookup(body: LookupRequest) -> ItemAnswerWire | JSONResponse:
        too_long = _too_long(body)
        if too_long is not None:
            logger.info("lookup: %s", too_long)
            return JSONResponse(status_code=400, content={"error": too_long})
        try:
            return await run_in_threadpool(_look_up, look_up, body)
        except Exception:
            logger.exception(
                "lookup: lookup_failed item_len=%d location_len=%d",
                len(body.item),
                len(body.location),
            )
            return JSONResponse(
                status_code=500, content={"error": "lookup_failed"}
            )

    return router


def _too_long(body: LookupRequest) -> str | None:
    if len(body.item) > MAX_ITEM_LEN:
        return "item_too_long"
    if len(body.location) > MAX_LOCATION_LEN:
        return "location_too_long"
    if body.provider is not None and len(body.provider) > MAX_PROVIDER_LEN:
        return "provider_too_long"
    return None


def _look_up(look_up: LookUpProvider, body: LookupRequest) -> ItemAnswerWire:
    with look_up() as use_case:
        result = use_case.execute(body.item, body.location, body.provider)
    return item_answer_to_wire(result)
