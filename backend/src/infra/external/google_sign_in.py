"""Google's OpenID Connect login, asked only whether someone signed in.

The scope is `openid` alone, and the answer's identifier is dropped: the
caller learns that the login finished, not whose it was (D78).
"""

import base64
import hashlib
import logging
import time
from collections.abc import Callable
from typing import Final
from urllib.parse import urlencode

import httpx2
from pydantic import BaseModel, ValidationError

from src.domain.drop_off.login import SignInRefusedError

logger = logging.getLogger(__name__)

_AUTHORIZE_URL: Final = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_URL: Final = "https://oauth2.googleapis.com/token"
_ISSUERS: Final = frozenset(
    {"https://accounts.google.com", "accounts.google.com"}
)
_TIMEOUT_S: Final = 10.0


class _TokenReply(BaseModel):
    id_token: str


class _Claims(BaseModel):
    iss: str
    aud: str
    exp: int
    nonce: str


class GoogleSignIn:
    _client_id: str
    _client_secret: str
    _http: httpx2.Client
    _clock: Callable[[], float]

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        http: httpx2.Client | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._http = http or httpx2.Client(timeout=_TIMEOUT_S)
        self._clock = clock

    def login_url(
        self, *, redirect_uri: str, state: str, nonce: str, verifier: str
    ) -> str:
        digest = hashlib.sha256(verifier.encode()).digest()
        query = {
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid",
            "state": state,
            "nonce": nonce,
            "code_challenge": base64.urlsafe_b64encode(digest)
            .rstrip(b"=")
            .decode(),
            "code_challenge_method": "S256",
        }
        return f"{_AUTHORIZE_URL}?{urlencode(query)}"

    def confirm(
        self, *, code: str, redirect_uri: str, nonce: str, verifier: str
    ) -> None:
        """Raises SignInRefusedError unless Google confirms this login."""
        try:
            reply = self._http.post(
                _TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "code_verifier": verifier,
                },
            )
        except httpx2.TransportError as exc:
            raise SignInRefusedError("Google could not be reached") from exc
        if not reply.is_success:
            logger.warning("google_sign_in: status=%d", reply.status_code)
            raise SignInRefusedError("Google refused the login")
        try:
            token = _TokenReply.model_validate_json(reply.content).id_token
            claims = _claims_of(token)
        except (ValidationError, ValueError) as exc:
            raise SignInRefusedError("Google's answer was unreadable") from exc
        if (
            claims.iss not in _ISSUERS
            or claims.aud != self._client_id
            or claims.nonce != nonce
            or claims.exp <= self._clock()
        ):
            raise SignInRefusedError("Google's answer was for another login")


def _claims_of(id_token: str) -> _Claims:
    """The token's claims. Its signature is not checked: it came straight
    from Google over TLS (OpenID Connect Core 3.1.3.7, step 6)."""
    _, body, _ = id_token.split(".")
    padded = body + "=" * (-len(body) % 4)
    return _Claims.model_validate_json(base64.urlsafe_b64decode(padded))
