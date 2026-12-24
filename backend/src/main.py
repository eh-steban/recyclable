"""FastAPI application entry point.

Startup checks (run when the ASGI lifespan starts):
  - ANTHROPIC_API_KEY must be non-empty in the environment.
  - DATABASE_URL must be non-empty in the environment.
  - Colorado's places file must load (TR-19).

The two variables are read from os.environ directly so that an unset
var is caught even if config.py provides a default (D6: boot check must
not be made inert by a settings-object fallback). Per spec § Boot-check
specification.

On failure the lifespan raises RuntimeError with a descriptive message,
or PlacesFileError naming the file and line.
uvicorn surfaces the traceback and exits non-zero; TestClient surfaces
it as an exception when raise_server_exceptions=True.

Reconciliation note (Phase 6): the plan text named src/api/main.py as
the file to receive routers and boot checks. The existing entry point
is src/main.py (per .claude/CLAUDE.md quick reference:
`uvicorn src.main:app` and per docker-compose). To avoid breaking the
uvicorn invocation, routers and boot checks live here instead.
"""

import logging
import os
from collections.abc import AsyncGenerator, Callable
from contextlib import (
    AbstractAsyncContextManager,
    AbstractContextManager,
    asynccontextmanager,
)

from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP

from src.api.deps import get_place_directory, open_look_up_item
from src.api.mcp.server import (
    FIND_DROP_OFF,
    MCP_PATH,
    DropOffTool,
    ItemLookUp,
    build_mcp_server,
)
from src.api.routes.admin import AdminRequestError, admin_error_response
from src.api.routes.admin import router as admin_router
from src.api.routes.lookup import build_lookup_router
from src.api.routes.pages import router as pages_router
from src.api.sign_in.setup import SignIn, build_sign_in
from src.application.answer_cache import AnswerCache
from src.config import settings
from src.infra.places.drop_off_sites import load_zip_points
from src.infra.places.place_reviews import load_reviewed_sites

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO)
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Lifespan -- boot checks run before the server accepts requests.
# ---------------------------------------------------------------------------


def _lifespan(
    mcp: FastMCP,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """Boot checks, then the MCP session manager for the app's life; the
    SDK requires it running before /mcp serves a request."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        _check_boot_config()
        _ = get_place_directory()
        logger.info("startup checks passed")
        async with mcp.session_manager.run():
            yield
        logger.info("shutdown")

    return lifespan


def _check_boot_config() -> None:
    """Raise RuntimeError with a descriptive message on missing env vars.

    Reads DATABASE_URL and ANTHROPIC_API_KEY from os.environ directly so
    that the check cannot be bypassed by a settings-object default value.
    Inspects both vars before raising so a single error enumerates every
    absent variable (per spec § Boot-check specification D6).
    """
    errors: list[str] = []
    if not os.environ.get("ANTHROPIC_API_KEY"):
        errors.append(
            "ANTHROPIC_API_KEY is not set or is empty."
            + " Export the key before starting the server."
        )
    if not os.environ.get("DATABASE_URL"):
        errors.append(
            "DATABASE_URL is not set or is empty."
            + " Export a valid Postgres URL before starting the server."
        )
    if errors:
        for msg in errors:
            logger.critical("boot check failed: %s", msg)
        raise RuntimeError(
            "Missing required configuration:\n" + "\n".join(errors)
        )


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------


# Opens a lookup that answers through the app's one answer cache.
type CachedLookUpProvider = Callable[
    [AnswerCache], AbstractContextManager[ItemLookUp]
]


def create_app(
    *,
    admin_enabled: bool,
    look_up: CachedLookUpProvider = open_look_up_item,
    client_ip_header: str = settings.client_ip_header,
    sign_in: SignIn | None = None,
) -> FastAPI:
    """Build the app; the admin routes exist only when `admin_enabled`
    (INV-AUTH-003, INV-AUTH-001, TR-12). The MCP server at /mcp (D57)
    and POST /lookup both answer with `look_up`, given the app's one
    answer cache. `find_drop_off` exists only with `sign_in` (DO-11)."""
    answer_cache = AnswerCache()

    def cached_look_up() -> AbstractContextManager[ItemLookUp]:
        return look_up(answer_cache)

    drop_off = (
        None
        if sign_in is None
        else DropOffTool(sign_in.find_drop_off, sign_in.provider.location_of)
    )
    mcp = build_mcp_server(cached_look_up, client_ip_header, drop_off)
    mcp_app = mcp.streamable_http_app()
    built = FastAPI(
        title="Recyclable Backend",
        version="0.1.0",
        lifespan=_lifespan(mcp),
    )
    # Read by tests, which start the session manager themselves.
    built.state.mcp_server = mcp
    built.state.answer_cache = answer_cache
    built.router.routes.extend(mcp_app.routes)
    built.include_router(build_lookup_router(cached_look_up))
    built.include_router(pages_router)
    if sign_in is not None:
        sign_in.mount(built, FIND_DROP_OFF, client_ip_header)
    if admin_enabled:
        built.include_router(admin_router)
        built.add_exception_handler(AdminRequestError, admin_error_response)
        logger.warning("admin routes mounted: ADMIN_ENABLED is set")

    @built.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return built


app = create_app(
    admin_enabled=settings.admin_enabled,
    sign_in=build_sign_in(
        settings,
        mcp_path=MCP_PATH,
        sites=load_reviewed_sites,
        zip_points=load_zip_points,
        places=get_place_directory,
    ),
)
