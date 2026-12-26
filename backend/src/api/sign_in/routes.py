"""Our page, and Google's return from the login (DO-3 to DO-5).

The login in progress, location included, travels in an encrypted cookie, so
neither Google nor the server's logs see the location.
"""

import logging
import secrets
from collections.abc import Callable, Mapping
from typing import Annotated, Final

from fastapi import APIRouter, Cookie, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from src.api.sign_in.page import refusal_page, sign_in_page
from src.api.sign_in.provider import SIGN_IN_PATH, AppRequest, SignInProvider
from src.api.sign_in.seal import Sealer
from src.domain.drop_off.login import Login, SignInRefusedError
from src.domain.drop_off.site import Point

logger = logging.getLogger(__name__)

RETURN_PATH: Final = f"{SIGN_IN_PATH}/return"
LOGIN_SECONDS: Final = 10 * 60
_COOKIE: Final = "sign_in"
_OPENED: Final = "opened"
_UNKNOWN_ZIP: Final = "That is not a Colorado ZIP code we know."
_ELSEWHERE: Final = "That location is outside Colorado. Enter a ZIP code."
_BUSY: Final = "Too many sign-ins from here. Wait a minute and try again."


class _Pending(BaseModel):
    """One login under way in one browser."""

    app: AppRequest
    latitude: float
    longitude: float
    state: str
    nonce: str
    verifier: str


def build_sign_in_router(
    *,
    provider: SignInProvider,
    sealer: Sealer,
    login: Login,
    zip_points: Mapping[str, Point],
    public_url: str,
    allow: Callable[[Request], bool],
) -> APIRouter:
    router = APIRouter(include_in_schema=False)
    return_url = f"{public_url}{RETURN_PATH}"
    secure = public_url.startswith("https://")

    def set_cookie(
        response: HTMLResponse | RedirectResponse, value: str
    ) -> None:
        response.set_cookie(
            _COOKIE,
            value,
            max_age=LOGIN_SECONDS,
            path=SIGN_IN_PATH,
            secure=secure,
            httponly=True,
            samesite="lax",
        )

    @router.get(SIGN_IN_PATH)
    def show(request: str = "") -> HTMLResponse:
        app = sealer.open(request, AppRequest, LOGIN_SECONDS)
        if app is None:
            return refusal_page("This sign-in link is too old or broken.")
        page = sign_in_page(app, request)
        set_cookie(page, _OPENED)
        return page

    @router.post(SIGN_IN_PATH, response_model=None)
    def submit(
        caller: Request,
        request: Annotated[str, Form()] = "",
        zip_code: Annotated[str, Form(alias="zip")] = "",
        latitude: Annotated[str, Form()] = "",
        longitude: Annotated[str, Form()] = "",
        sign_in: Annotated[str | None, Cookie()] = None,
    ) -> HTMLResponse | RedirectResponse:
        if not allow(caller):
            return refusal_page(_BUSY)
        app = sealer.open(request, AppRequest, LOGIN_SECONDS)
        # A Lax cookie stays home when another site posts the form, so the
        # person has seen the page.
        if app is None or sign_in is None:
            return refusal_page("Open the sign-in page again from your app.")
        point = _point(zip_code, latitude, longitude, zip_points)
        if point is None:
            problem = _UNKNOWN_ZIP if zip_code.strip() else _ELSEWHERE
            return sign_in_page(app, request, problem)
        pending = _Pending(
            app=app,
            latitude=point.latitude,
            longitude=point.longitude,
            state=secrets.token_urlsafe(32),
            nonce=secrets.token_urlsafe(32),
            verifier=secrets.token_urlsafe(48),
        )
        response = RedirectResponse(
            login.login_url(
                redirect_uri=return_url,
                state=pending.state,
                nonce=pending.nonce,
                verifier=pending.verifier,
            ),
            status_code=303,
        )
        set_cookie(response, sealer.seal(pending))
        return response

    @router.get(RETURN_PATH, response_model=None)
    def finish(
        caller: Request,
        state: str = "",
        code: str = "",
        sign_in: Annotated[str | None, Cookie()] = None,
    ) -> HTMLResponse | RedirectResponse:
        if not allow(caller):
            return refusal_page(_BUSY)
        pending = sealer.open(sign_in or "", _Pending, LOGIN_SECONDS)
        if pending is None or not secrets.compare_digest(
            pending.state.encode(), state.encode()
        ):
            return refusal_page("This sign-in started somewhere else.")
        response: HTMLResponse | RedirectResponse
        try:
            if not code:
                raise SignInRefusedError("Google did not sign you in")
            login.confirm(
                code=code,
                redirect_uri=return_url,
                nonce=pending.nonce,
                verifier=pending.verifier,
            )
        except SignInRefusedError as exc:
            logger.info("sign_in: refused reason=%s", exc)
            response = refusal_page(f"{exc}.")
        else:
            response = RedirectResponse(
                provider.finish(
                    pending.app, Point(pending.latitude, pending.longitude)
                ),
                status_code=303,
                headers={"Cache-Control": "no-store"},
            )
        response.delete_cookie(_COOKIE, path=SIGN_IN_PATH)
        return response

    return router


def _point(
    zip_code: str,
    latitude: str,
    longitude: str,
    zip_points: Mapping[str, Point],
) -> Point | None:
    """The person's point to about a kilometer; None outside Colorado."""
    if zip_code.strip():
        exact = zip_points.get(zip_code.strip())
    else:
        try:
            exact = Point(float(latitude), float(longitude))
        except ValueError:
            return None
        if not (36.9 <= exact.latitude <= 41.1):
            return None
        if not (-109.1 <= exact.longitude <= -102.0):
            return None
    if exact is None:
        return None
    return Point(round(exact.latitude, 2), round(exact.longitude, 2))
