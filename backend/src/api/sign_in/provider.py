"""The OAuth server MCP clients sign in to; the login itself is Google's.

Nothing is stored about a person: a client's registration is sealed into
its own client id, and the location into the access token its app holds
(D79). A finished login, location included, waits in memory for its app:
good for a minute and, if never claimed, cleared by the next login after.
"""

import secrets
import threading
from collections.abc import Callable
from typing import Final, override
from urllib.parse import urlencode

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl, BaseModel

from src.api.sign_in.seal import Sealer
from src.domain.drop_off.site import Point

SIGN_IN_PATH: Final = "/sign-in"
TOKEN_SECONDS: Final = 12 * 60 * 60
CODE_SECONDS: Final = 60
_MAX_CLIENT_NAME: Final = 80
_MAX_REDIRECTS: Final = 10
_LOOPBACK: Final = frozenset({"localhost", "127.0.0.1", "[::1]"})


class AppRequest(BaseModel):
    """What an app asked for when it sent the person to sign in."""

    client_id: str
    client_name: str
    redirect_uri: str
    redirect_uri_provided_explicitly: bool
    code_challenge: str
    state: str | None


class _Client(BaseModel):
    client: OAuthClientInformationFull


class _Grant(BaseModel):
    """What an access token holds."""

    client_id: str
    latitude: float
    longitude: float
    expires_at: int


class LocatedCode(AuthorizationCode):
    latitude: float
    longitude: float


class SignInProvider(
    OAuthAuthorizationServerProvider[LocatedCode, RefreshToken, AccessToken]
):
    _sealer: Sealer
    _resource: str
    _public_url: str
    _clock: Callable[[], float]
    _codes: dict[str, LocatedCode]
    # Logins finish on worker threads; apps claim codes on the event loop.
    _lock: threading.Lock

    def __init__(
        self,
        *,
        sealer: Sealer,
        public_url: str,
        resource: str,
        clock: Callable[[], float],
    ) -> None:
        self._sealer = sealer
        self._public_url = public_url
        self._resource = resource
        self._clock = clock
        self._codes = {}
        self._lock = threading.Lock()

    # -- apps ----------------------------------------------------------------

    @override
    async def register_client(
        self, client_info: OAuthClientInformationFull
    ) -> None:
        """Seals the registration into the client id it answers with."""
        redirects = client_info.redirect_uris or []
        if not 1 <= len(redirects) <= _MAX_REDIRECTS or not all(
            _may_receive_a_code(uri) for uri in redirects
        ):
            raise RegistrationError(
                "invalid_redirect_uri",
                "redirect URIs must be https, or http on this computer",
            )
        kept = OAuthClientInformationFull(
            client_id="",
            client_secret=client_info.client_secret,
            redirect_uris=redirects,
            token_endpoint_auth_method=client_info.token_endpoint_auth_method,
            client_name=(client_info.client_name or "")[:_MAX_CLIENT_NAME],
            scope=client_info.scope,
        )
        client_info.client_id = self._sealer.seal(_Client(client=kept))

    @override
    async def get_client(
        self, client_id: str
    ) -> OAuthClientInformationFull | None:
        opened = self._sealer.open(client_id, _Client)
        if opened is None:
            return None
        return opened.client.model_copy(update={"client_id": client_id})

    # -- signing in ----------------------------------------------------------

    @override
    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        """The address of our own page, which asks for the location."""
        if params.resource not in (None, self._resource):
            raise AuthorizeError("invalid_request", "unknown resource")
        request = AppRequest(
            client_id=client.client_id or "",
            client_name=client.client_name or "",
            redirect_uri=str(params.redirect_uri),
            redirect_uri_provided_explicitly=(
                params.redirect_uri_provided_explicitly
            ),
            code_challenge=params.code_challenge,
            state=params.state,
        )
        query = urlencode({"request": self._sealer.seal(request)})
        return f"{self._public_url}{SIGN_IN_PATH}?{query}"

    def finish(self, request: AppRequest, point: Point) -> str:
        """The app's address to return to, with a single-use code."""
        now = self._clock()
        code = secrets.token_urlsafe(32)
        located = LocatedCode(
            code=code,
            scopes=[],
            expires_at=now + CODE_SECONDS,
            client_id=request.client_id,
            code_challenge=request.code_challenge,
            redirect_uri=AnyUrl(request.redirect_uri),
            redirect_uri_provided_explicitly=(
                request.redirect_uri_provided_explicitly
            ),
            resource=self._resource,
            latitude=point.latitude,
            longitude=point.longitude,
        )
        with self._lock:
            self._codes = {
                c: k for c, k in self._codes.items() if k.expires_at > now
            }
            self._codes[code] = located
        return construct_redirect_uri(
            request.redirect_uri, code=code, state=request.state
        )

    @override
    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> LocatedCode | None:
        found = self._codes.get(authorization_code)
        if found is None or found.client_id != client.client_id:
            return None
        return found

    @override
    async def exchange_authorization_code(
        self,
        client: OAuthClientInformationFull,
        authorization_code: LocatedCode,
    ) -> OAuthToken:
        with self._lock:
            found = self._codes.pop(authorization_code.code, None)
        if found is None:
            raise TokenError("invalid_grant", "the code was already used")
        grant = _Grant(
            client_id=authorization_code.client_id,
            latitude=authorization_code.latitude,
            longitude=authorization_code.longitude,
            expires_at=int(self._clock()) + TOKEN_SECONDS,
        )
        return OAuthToken(
            access_token=self._sealer.seal(grant), expires_in=TOKEN_SECONDS
        )

    # -- tokens --------------------------------------------------------------

    def location_of(self, authorization: str | None) -> Point | None:
        """The point in an `Authorization` header's token; None when there
        is no valid one."""
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.casefold() != "bearer":
            return None
        grant = self._open_grant(token.strip())
        return None if grant is None else Point(grant.latitude, grant.longitude)

    def _open_grant(self, token: str) -> _Grant | None:
        grant = self._sealer.open(token, _Grant)
        if grant is None or grant.expires_at <= self._clock():
            return None
        return grant

    @override
    async def load_access_token(self, token: str) -> AccessToken | None:
        grant = self._open_grant(token)
        if grant is None:
            return None
        return AccessToken(
            token=token,
            client_id=grant.client_id,
            scopes=[],
            expires_at=grant.expires_at,
            resource=self._resource,
        )

    @override
    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        """None: a new location is asked for once the token has run out."""
        return None

    @override
    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        raise TokenError("invalid_grant", "sign in again")

    @override
    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        """Unused: no revocation route is served, as no token is stored."""


def _may_receive_a_code(uri: AnyUrl) -> bool:
    if uri.username or uri.password:
        return False
    return uri.scheme == "https" or (
        uri.scheme == "http" and uri.host in _LOOPBACK
    )
