"""FastAPI application entry point.

Startup checks (run when the ASGI lifespan starts):
  - DATABASE_URL must be non-empty in the environment.
  - Colorado's and the US places files must load (TR-19).

DATABASE_URL is read from os.environ directly so that an unset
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

from src.api.deps import get_place_directory, get_us_places, open_look_up_item
from src.api.mcp.server import (
    FIND_DROP_OFF,
    MCP_PATH,
    DropOffTool,
    ItemLookUp,
    build_mcp_server,
)
from src.api.request_gate import RequestGate
from src.api.routes.about import router as about_router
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
# The MCP SDK logs a malformed call with what the caller typed in it, straight
# to the root logger, and unknown tool names to its own (D105). A logger's
# filter leaves records from other loggers alone.
logging.getLogger().addFilter(lambda _record: False)
logging.getLogger("mcp.server.lowlevel.server").setLevel(logging.ERROR)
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
        _ = get_place_directory(), get_us_places()
        logger.info("startup checks passed")
        async with mcp.session_manager.run():
            yield
        logger.info("shutdown")

    return lifespan


def _check_boot_config() -> None:
    if not os.environ.get("DATABASE_URL"):
        msg = (
            "DATABASE_URL is not set or is empty."
            + " Export a valid Postgres URL before starting the server."
        )
        logger.critical("boot check failed: %s", msg)
        raise RuntimeError(msg)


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
    web_api_enabled: bool = True,
    look_up: CachedLookUpProvider = open_look_up_item,
    client_ip_header: str = settings.client_ip_header,
    sign_in: SignIn | None = None,
) -> FastAPI:
    """Build the app; the admin routes exist only when `admin_enabled`
    (INV-AUTH-003, INV-AUTH-001, TR-12), and the website's routes only when
    `web_api_enabled` (D104). The MCP server at /mcp (D57)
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
        openapi_url="/openapi.json" if web_api_enabled else None,
    )
    # Read by tests, which start the session manager themselves.
    built.state.mcp_server = mcp
    built.state.answer_cache = answer_cache
    built.router.routes.extend(mcp_app.routes)
    built.include_router(about_router)
    if web_api_enabled:
        built.include_router(build_lookup_router(cached_look_up))
        built.include_router(pages_router)
    if sign_in is not None:
        sign_in.mount(built, FIND_DROP_OFF, client_ip_header)
    # Added last, so it runs before the sign-in gate reads a body. Lookups
    # all come from the frontend's one address (D104), and the admin pages
    # from the owner.
    built.add_middleware(
        RequestGate,
        path=MCP_PATH,
        client_ip_header=client_ip_header,
        unlimited=("/lookup",) if web_api_enabled else (),
        local=("/admin/",) if admin_enabled else (),
    )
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
    web_api_enabled=settings.web_api_enabled,
    sign_in=build_sign_in(
        settings,
        mcp_path=MCP_PATH,
        sites=load_reviewed_sites,
        zip_points=load_zip_points,
        places=get_place_directory,
    ),
)
