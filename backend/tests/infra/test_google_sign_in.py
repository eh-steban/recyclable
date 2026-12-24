"""Google's login, asked over a stand-in connection (D78)."""

import base64
import hashlib
import json
import logging
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest

from src.domain.drop_off.login import SignInRefusedError
from src.infra.external.google_sign_in import GoogleSignIn

_NOW = 1_800_000_000
_CLAIMS: dict[str, object] = {
    "iss": "https://accounts.google.com",
    "aud": "our-id",
    "exp": _NOW + 60,
    "nonce": "n",
    "sub": "someone",
}


def _id_token(claims: dict[str, object]) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=")
    return f"header.{body.decode()}.signature"


def _google(
    answer: Callable[[httpx2.Request], httpx2.Response],
) -> GoogleSignIn:
    return GoogleSignIn(
        "our-id",
        "our-secret",
        http=httpx2.Client(transport=httpx2.MockTransport(answer)),
        clock=lambda: _NOW,
    )


def _confirm(google: GoogleSignIn) -> None:
    google.confirm(
        code="c", redirect_uri="https://us.test/r", nonce="n", verifier="v"
    )


def test_only_the_login_itself_is_asked_for() -> None:
    url = _google(lambda _r: httpx2.Response(500)).login_url(
        redirect_uri="https://us.test/r", state="s", nonce="n", verifier="v"
    )

    query = parse_qs(urlsplit(url).query)
    assert urlsplit(url).netloc == "accounts.google.com"
    assert query["scope"] == ["openid"]
    assert query["code_challenge_method"] == ["S256"]
    digest = hashlib.sha256(b"v").digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert query["code_challenge"] == [challenge]
    assert (query["state"], query["nonce"]) == (["s"], ["n"])
    assert query["client_id"] == ["our-id"]
    assert query["redirect_uri"] == ["https://us.test/r"]
    assert "our-secret" not in url


def test_googles_confirmation_is_accepted_and_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    sent: list[dict[str, list[str]]] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(parse_qs(request.content.decode()))
        return httpx2.Response(200, json={"id_token": _id_token(_CLAIMS)})

    _confirm(_google(answer))

    assert sent == [
        {
            "grant_type": ["authorization_code"],
            "code": ["c"],
            "code_verifier": ["v"],
            "client_id": ["our-id"],
            "client_secret": ["our-secret"],
            "redirect_uri": ["https://us.test/r"],
        }
    ]
    assert "someone" not in caplog.text
    assert _id_token(_CLAIMS) not in caplog.text


@pytest.mark.parametrize(
    "change",
    [
        {"nonce": "another"},
        {"aud": "another-app"},
        {"iss": "https://evil.test"},
        {"exp": _NOW},
    ],
)
def test_an_answer_for_another_login_is_refused(
    change: dict[str, object],
) -> None:
    token = _id_token({**_CLAIMS, **change})
    google = _google(lambda _r: httpx2.Response(200, json={"id_token": token}))

    with pytest.raises(SignInRefusedError, match="another login"):
        _confirm(google)


@pytest.mark.parametrize(
    "reply",
    [
        httpx2.Response(400, json={"error": "invalid_grant"}),
        httpx2.Response(200, text="<html>"),
        httpx2.Response(200, json={"id_token": "not-a-token"}),
        httpx2.Response(200, json={"id_token": "a.!!!.c"}),
    ],
)
def test_a_refusal_or_unreadable_answer_is_refused(
    reply: httpx2.Response,
) -> None:
    with pytest.raises(SignInRefusedError):
        _confirm(_google(lambda _r: reply))


def test_google_out_of_reach_is_a_refusal() -> None:
    def drop(_request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route")

    with pytest.raises(SignInRefusedError, match="reached"):
        _confirm(_google(drop))
