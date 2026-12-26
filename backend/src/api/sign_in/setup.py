"""Sign-in and the tool behind it, built from the server's settings."""

import time
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass

from fastapi import FastAPI
from mcp.server.auth.routes import (
    build_resource_metadata_url,
    create_auth_routes,
    create_protected_resource_routes,
)
from mcp.server.auth.settings import ClientRegistrationOptions
from pydantic import AnyHttpUrl

from src.api.rate_limit import RateLimit, client_key
from src.api.sign_in.gate import SignInGate
from src.api.sign_in.provider import SignInProvider
from src.api.sign_in.routes import build_sign_in_router
from src.api.sign_in.seal import Sealer
from src.application.find_drop_off import FindDropOff
from src.config import Settings
from src.domain.drop_off.login import Login
from src.domain.drop_off.site import Point, SiteDirectory
from src.domain.retrieval.location_resolver import PlaceDirectory
from src.infra.external.google_sign_in import GoogleSignIn


class SignInConfigError(Exception):
    """Sign-in is only partly configured, or its key is not one."""


@dataclass(frozen=True, slots=True)
class SignIn:
    find_drop_off: FindDropOff
    provider: SignInProvider
    sealer: Sealer
    login: Login
    zip_points: Mapping[str, Point]
    public_url: str
    mcp_path: str

    def mount(self, app: FastAPI, tool: str, client_ip_header: str) -> None:
        """Adds the OAuth routes and page, and the 401 for `tool`."""
        rate_limit = RateLimit()
        issuer = AnyHttpUrl(self.public_url)
        resource = AnyHttpUrl(f"{self.public_url}{self.mcp_path}")
        app.router.routes.extend(
            create_auth_routes(
                self.provider,
                issuer,
                client_registration_options=ClientRegistrationOptions(
                    enabled=True
                ),
            )
        )
        app.router.routes.extend(
            create_protected_resource_routes(
                resource, [issuer], resource_name="Recyclable"
            )
        )
        app.include_router(
            build_sign_in_router(
                provider=self.provider,
                sealer=self.sealer,
                login=self.login,
                zip_points=self.zip_points,
                public_url=self.public_url,
                allow=lambda request: rate_limit.allow(
                    client_key(request, client_ip_header)
                ),
            )
        )
        app.add_middleware(
            SignInGate,
            path=self.mcp_path,
            tool=tool,
            signed_in=lambda header: (
                self.provider.location_of(header) is not None
            ),
            metadata_url=str(build_resource_metadata_url(resource)),
        )


def build_sign_in(
    settings: Settings,
    *,
    mcp_path: str,
    sites: Callable[[], Callable[[], SiteDirectory]],
    zip_points: Callable[[], Mapping[str, Point]],
    places: Callable[[], PlaceDirectory],
    login: Login | None = None,
    clock: Callable[[], float] = time.time,
) -> SignIn | None:
    """None when no sign-in setting is set (DO-11). `sites` is called only
    past that, so a bad list stops only a server that uses it. Raises
    SignInConfigError when only some are, or the key is unusable."""
    values = {
        "PUBLIC_URL": settings.public_url,
        "GOOGLE_CLIENT_ID": settings.google_client_id,
        "GOOGLE_CLIENT_SECRET": settings.google_client_secret,
        "SIGN_IN_KEY": settings.sign_in_key,
    }
    missing = [name for name, value in values.items() if not value]
    if len(missing) == len(values):
        return None
    if missing:
        raise SignInConfigError(f"sign-in also needs {', '.join(missing)}")
    try:
        sealer = Sealer(settings.sign_in_key, clock)
    except ValueError as exc:
        raise SignInConfigError("SIGN_IN_KEY is not a Fernet key") from exc
    public_url = settings.public_url.rstrip("/")
    points = zip_points()
    return SignIn(
        find_drop_off=FindDropOff(sites(), _places_at(points, places())),
        provider=SignInProvider(
            sealer=sealer,
            public_url=public_url,
            resource=f"{public_url}{mcp_path}",
            clock=clock,
        ),
        sealer=sealer,
        login=login
        or GoogleSignIn(
            settings.google_client_id, settings.google_client_secret
        ),
        zip_points=points,
        public_url=public_url,
        mcp_path=mcp_path,
    )


def _places_at(
    points: Mapping[str, Point], directory: PlaceDirectory
) -> Callable[[Point], Collection[str]]:
    """The cities of the ZIP whose point is closest."""

    def places_at(person: Point) -> Collection[str]:
        zcta = min(points, key=lambda z: person.miles_to(points[z]))
        return directory.zctas.get(zcta, ())

    return places_at
