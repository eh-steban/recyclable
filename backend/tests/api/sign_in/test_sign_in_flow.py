"""Signing in to `find_drop_off`, by the MCP SDK's own OAuth client, with a
stand-in for Google (DO-1 to DO-7, DO-10)."""

import base64
import hashlib
import json
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import cast, override
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP
from mcp.shared.auth import (
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)
from pydantic import AnyUrl

from src.api.mcp.server import MCP_PATH
from src.api.rate_limit import RATE_LIMIT
from src.api.sign_in.provider import TOKEN_SECONDS
from src.api.sign_in.setup import SignInConfigError, build_sign_in
from src.config import Settings
from src.domain.drop_off.site import SiteDirectory
from src.infra.places.census_places import load_places
from src.infra.places.drop_off_sites import load_zip_points
from src.main import create_app
from tests.utils.fakes.login import GOOD_CODE, FakeLogin
from tests.utils.mcp_client import answer_of, mcp_session
from tests.utils.places import load_example_sites

_URL = "http://localhost:8000"
_APP_RETURN = "http://localhost:9999/callback"
_ZIP = "80202"
_KEY = Fernet.generate_key().decode()


class _Clock:
    now: float = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


def _settings(**changes: str) -> Settings:
    values = {
        "public_url": _URL,
        "google_client_id": "id",
        "google_client_secret": "secret",
        "sign_in_key": _KEY,
    }
    return Settings.model_validate({**values, **changes})


def _app(
    login: FakeLogin,
    clock: Callable[[], float],
    sites: Callable[[], SiteDirectory] = load_example_sites,
) -> FastAPI:
    return create_app(
        admin_enabled=False,
        sign_in=build_sign_in(
            _settings(),
            mcp_path=MCP_PATH,
            sites=lambda: sites,
            zip_points=load_zip_points,
            places=load_places,
            login=login,
            clock=clock,
        ),
    )


class _Storage(TokenStorage):
    """Where an MCP client keeps its registration and token."""

    tokens: OAuthToken | None = None
    client: OAuthClientInformationFull | None = None

    @override
    async def get_tokens(self) -> OAuthToken | None:
        return self.tokens

    @override
    async def set_tokens(self, tokens: OAuthToken) -> None:
        self.tokens = tokens

    @override
    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self.client

    @override
    async def set_client_info(
        self, client_info: OAuthClientInformationFull
    ) -> None:
        self.client = client_info


def _browser(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=_URL
    )


def _hidden_request(address: str) -> str:
    return parse_qs(urlsplit(address).query)["request"][0]


class _Person:
    """Opens the address the app sends them to, and signs in."""

    def __init__(self, app: FastAPI, where: dict[str, str]) -> None:
        self._app: FastAPI = app
        self._where: dict[str, str] = where
        self.returned_to: str = ""
        self.opened: int = 0

    async def open(self, address: str) -> None:
        self.opened += 1
        async with _browser(self._app) as browser:
            sent_on = await browser.get(address)
            page = sent_on.headers["location"]
            _ = await browser.get(page)
            sent = await _submitted(browser, page, **self._where)
            assert sent.status_code == 303
            state = parse_qs(urlsplit(sent.headers["location"]).query)["state"]
            back = await browser.get(
                "/sign-in/return", params={"state": state[0], "code": GOOD_CODE}
            )
            assert back.status_code == 303
            self.returned_to = back.headers["location"]

    async def answer(self) -> tuple[str, str | None]:
        query = parse_qs(urlsplit(self.returned_to).query)
        return query["code"][0], query["state"][0]


@asynccontextmanager
async def _signed_in_session(
    app: FastAPI, person: _Person, storage: _Storage
) -> AsyncGenerator[ClientSession]:
    auth = OAuthClientProvider(
        server_url=f"{_URL}{MCP_PATH}",
        client_metadata=OAuthClientMetadata(
            client_name="Test <b>app</b>",
            redirect_uris=[AnyUrl(_APP_RETURN)],
            token_endpoint_auth_method="none",
        ),
        storage=storage,
        redirect_handler=person.open,
        callback_handler=person.answer,
    )
    server = cast(FastMCP, app.state.mcp_server)
    async with (
        server.session_manager.run(),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=_URL, auth=auth
        ) as http,
        streamable_http_client(f"{_URL}{MCP_PATH}", http_client=http) as (
            read,
            write,
            _,
        ),
        ClientSession(read, write) as session,
    ):
        _ = await session.initialize()
        yield session


def _content(result: object) -> dict[str, object]:
    return cast(
        dict[str, object], getattr(result, "structuredContent", None) or {}
    )


@pytest.mark.parametrize(
    "where",
    [
        {"zip": _ZIP},
        {"latitude": "39.75123", "longitude": "-104.99456"},
    ],
)
async def test_a_person_signs_in_and_gets_the_nearest_places(
    where: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    app = _app(FakeLogin(), _Clock())
    person, storage = _Person(app, where), _Storage()

    async with _signed_in_session(app, person, storage) as session:
        tools = await session.list_tools()
        opened_before_the_call = person.opened
        result = await session.call_tool("find_drop_off", {"item": "a couch"})

    answer = answer_of(result)
    places = cast(list[dict[str, object]], answer["places"])
    miles = [cast(float, p["straight_line_miles"]) for p in places]
    assert {t.name for t in tools.tools} == {"check_item", "find_drop_off"}
    assert all("`notice`" in (t.description or "") for t in tools.tools)
    assert opened_before_the_call == 0
    assert person.opened == 1
    assert len(places) == 3
    assert miles == sorted(miles)
    [pickup] = cast(list[dict[str, object]], answer["home_pickups"])
    assert pickup["name"] == "Example Large Item Pickup"
    assert pickup["who"] == "Only for addresses in Denver."
    assert answer["reviewed"] is False
    assert storage.tokens is not None
    # What the page promised: about a kilometer.
    kept = ("39.75", "-104.99")
    for private in (*where.values(), *kept, storage.tokens.access_token):
        assert private not in caplog.text


async def test_a_list_that_cannot_be_read_gives_only_a_fixed_error() -> None:
    def unread() -> SiteDirectory:
        raise LookupError("no list on db.internal")

    app = _app(FakeLogin(), _Clock(), unread)

    async with _signed_in_session(
        app, _Person(app, {"zip": _ZIP}), _Storage()
    ) as session:
        result = await session.call_tool("find_drop_off", {"item": "couch"})

    assert result.isError is True
    assert _content(result) == {"error": "lookup_failed"}
    assert "db.internal" not in result.model_dump_json()


async def test_an_item_no_place_takes_names_no_place() -> None:
    app = _app(FakeLogin(), _Clock())

    async with _signed_in_session(
        app, _Person(app, {"zip": _ZIP}), _Storage()
    ) as session:
        result = await session.call_tool("find_drop_off", {"item": "a canoe"})

    answer = _content(result)
    assert (answer["item_kind"], answer["places"]) == (None, [])


async def test_a_person_outside_denver_is_not_offered_its_pickup() -> None:
    app = _app(FakeLogin(), _Clock())

    async with _signed_in_session(
        app, _Person(app, {"zip": "80302"}), _Storage()
    ) as session:
        result = await session.call_tool("find_drop_off", {"item": "couch"})

    answer = _content(result)
    assert (answer["item_kind"], answer["home_pickups"]) == ("furniture", [])


_MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


def _call(tool: str, **arguments: str) -> dict[str, object]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }


async def _call_with(
    app: FastAPI, token: str | None, call: dict[str, object] | None = None
) -> httpx.Response:
    headers = dict(_MCP_HEADERS)
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    server = cast(FastMCP, app.state.mcp_server)
    async with server.session_manager.run(), _browser(app) as http:
        return await http.post(
            MCP_PATH,
            headers=headers,
            json=call or _call("find_drop_off", item="couch"),
        )


@pytest.mark.parametrize("token", [None, "made-up"])
async def test_a_call_with_no_valid_token_is_told_where_to_sign_in(
    token: str | None,
) -> None:
    reply = await _call_with(_app(FakeLogin(), _Clock()), token)

    assert reply.status_code == 401
    assert (
        f'resource_metadata="{_URL}/.well-known/oauth-protected-resource/mcp"'
        in reply.headers["www-authenticate"]
    )


@pytest.mark.parametrize("token", [None, "made-up"])
async def test_check_item_needs_no_sign_in(token: str | None) -> None:
    reply = await _call_with(
        _app(FakeLogin(), _Clock()),
        token,
        _call("check_item", item="x" * 5000, location="Denver"),
    )

    # Its own refusal, reached without a database: the gate let it by.
    assert reply.status_code == 200
    assert _content_of(reply)["error"] == "item_too_long"


def _content_of(reply: httpx.Response) -> dict[str, object]:
    body = cast(dict[str, dict[str, object]], reply.json())
    assert body["result"]["isError"] is True
    return cast(dict[str, object], body["result"]["structuredContent"])


async def test_a_call_too_big_to_be_real_is_refused_unread() -> None:
    call = json.dumps(_call("find_drop_off", item="couch")).encode()

    async def body() -> AsyncGenerator[bytes]:
        yield b" " * 70_000
        yield call

    app = _app(FakeLogin(), _Clock())
    server = cast(FastMCP, app.state.mcp_server)
    async with server.session_manager.run(), _browser(app) as http:
        reply = await http.post(
            MCP_PATH,
            headers={**_MCP_HEADERS, "Content-Type": "application/json"},
            content=body(),
        )

    assert reply.status_code == 413


async def test_an_overlong_item_is_refused() -> None:
    app = _app(FakeLogin(), _Clock())

    async with _signed_in_session(
        app, _Person(app, {"zip": _ZIP}), _Storage()
    ) as session:
        result = await session.call_tool("find_drop_off", {"item": "x" * 5000})

    assert result.isError
    assert _content(result)["error"] == "item_too_long"


async def test_too_many_calls_are_refused() -> None:
    app = _app(FakeLogin(), _Clock())
    storage = _Storage()
    async with _signed_in_session(
        app, _Person(app, {"zip": _ZIP}), storage
    ) as session:
        results = [
            await session.call_tool("find_drop_off", {"item": "couch"})
            for _ in range(RATE_LIMIT + 1)
        ]

    assert not results[-2].isError
    assert _content(results[-1])["error"] == "rate_limited"


async def _registered(
    browser: httpx.AsyncClient, uri: str, name: str = "Test <b>app</b>"
) -> httpx.Response:
    return await browser.post(
        "/register",
        json={
            "client_name": name,
            "redirect_uris": [uri],
            "token_endpoint_auth_method": "none",
        },
    )


async def _page_address(
    browser: httpx.AsyncClient, name: str = "Test <b>app</b>"
) -> str:
    client = (await _registered(browser, _APP_RETURN, name)).json()
    reply = await browser.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client["client_id"],
            "redirect_uri": _APP_RETURN,
            "code_challenge": "c" * 43,
            "code_challenge_method": "S256",
            "state": "s",
        },
    )
    return reply.headers["location"]


async def _submitted(
    browser: httpx.AsyncClient, address: str, **where: str
) -> httpx.Response:
    return await browser.post(
        "/sign-in", data={"request": _hidden_request(address), **where}
    )


async def test_a_token_stops_working_after_twelve_hours() -> None:
    clock = _Clock()
    app = _app(FakeLogin(), clock)
    storage = _Storage()
    async with _signed_in_session(
        app, _Person(app, {"zip": _ZIP}), storage
    ) as session:
        _ = await session.call_tool("find_drop_off", {"item": "couch"})
    assert storage.tokens is not None
    token = storage.tokens.access_token

    clock.now += TOKEN_SECONDS - 1
    in_time = await _call_with(_app(FakeLogin(), clock), token)
    clock.now += 1
    late = await _call_with(_app(FakeLogin(), clock), token)

    assert (in_time.status_code, late.status_code) == (200, 401)


async def test_the_page_names_the_app_and_cannot_be_framed() -> None:
    login = FakeLogin()
    async with _browser(_app(login, _Clock())) as browser:
        page = await browser.get(await _page_address(browser))

    assert "Test &lt;b&gt;app&lt;/b&gt;" in page.text
    assert "localhost:9999" in page.text
    assert "approximate location" in page.text
    assert "Use my location instead" in page.text
    assert login.sent == []
    cookie = page.headers["set-cookie"].casefold()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    policy = page.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in policy
    script = page.text.partition("<script>")[2].partition("</script>")[0]
    digest = hashlib.sha256(script.encode()).digest()
    assert f"'sha256-{base64.b64encode(digest).decode()}'" in policy


@pytest.mark.parametrize(
    "where",
    [
        {"zip": "10001"},
        {"zip": "Denver"},
        {"latitude": "40.7", "longitude": "-74.0"},
        {"latitude": "nan", "longitude": "nan"},
        {},
    ],
)
async def test_a_place_outside_colorado_does_not_go_on_to_google(
    where: dict[str, str],
) -> None:
    login = FakeLogin()
    async with _browser(_app(login, _Clock())) as browser:
        address = await _page_address(browser)
        _ = await browser.get(address)

        reply = await _submitted(browser, address, **where)

    assert reply.status_code == 400
    assert "Colorado" in reply.text
    assert login.sent == []


async def test_a_form_posted_from_another_site_is_refused() -> None:
    app = _app(FakeLogin(), _Clock())
    async with _browser(app) as browser:
        address = await _page_address(browser)

        reply = await _submitted(browser, address, zip=_ZIP)

    assert reply.status_code == 400


async def test_a_login_finishes_only_in_the_browser_that_began_it() -> None:
    login = FakeLogin()
    app = _app(login, _Clock())
    async with _browser(app) as browser, _browser(app) as other:
        address = await _page_address(browser)
        _ = await browser.get(address)
        _ = await _submitted(browser, address, zip=_ZIP)
        returned = {"state": login.sent[0]["state"], "code": GOOD_CODE}

        elsewhere = await other.get("/sign-in/return", params=returned)
        wrong_state = await browser.get(
            "/sign-in/return", params={**returned, "state": "x"}
        )

    assert (elsewhere.status_code, wrong_state.status_code) == (400, 400)


async def test_a_login_is_refused_after_ten_minutes() -> None:
    login, clock = FakeLogin(), _Clock()
    async with _browser(_app(login, clock)) as browser:
        address = await _page_address(browser)
        _ = await browser.get(address)
        _ = await _submitted(browser, address, zip=_ZIP)
        clock.now += 601

        late = await browser.get(
            "/sign-in/return",
            params={"state": login.sent[0]["state"], "code": GOOD_CODE},
        )
        late_page = await browser.get(address)

    assert (late.status_code, late_page.status_code) == (400, 400)


async def test_a_login_already_used_gives_the_app_nothing_more() -> None:
    login = FakeLogin()
    async with _browser(_app(login, _Clock())) as browser:
        address = await _page_address(browser)
        _ = await browser.get(address)
        _ = await _submitted(browser, address, zip=_ZIP)
        kept = dict(browser.cookies)
        returned = {"state": login.sent[0]["state"], "code": GOOD_CODE}

        first = await browser.get("/sign-in/return", params=returned)
        again = await browser.get("/sign-in/return", params=returned)
        browser.cookies.update(kept)
        with_the_old_cookie = await browser.get(
            "/sign-in/return", params=returned
        )

    assert first.status_code == 303
    assert (again.status_code, with_the_old_cookie.status_code) == (400, 400)


@pytest.mark.parametrize("code", ["", "no"])
async def test_a_login_google_refuses_gives_the_app_nothing(code: str) -> None:
    login = FakeLogin()
    async with _browser(_app(login, _Clock())) as browser:
        address = await _page_address(browser)
        _ = await browser.get(address)
        _ = await _submitted(browser, address, zip=_ZIP)

        reply = await browser.get(
            "/sign-in/return",
            params={"state": login.sent[0]["state"], "code": code},
        )

    assert reply.status_code == 400
    assert "location" not in reply.headers


@pytest.mark.parametrize(
    ("uri", "status"),
    [
        ("https://app.test/callback", 201),
        ("http://127.0.0.1:4000/callback", 201),
        ("http://app.test/callback", 400),
        ("javascript:alert(1)", 400),
        ("https://claude.ai@evil.test/callback", 400),
    ],
)
async def test_an_app_may_only_return_over_https_or_to_this_computer(
    uri: str, status: int
) -> None:
    async with _browser(_app(FakeLogin(), _Clock())) as browser:
        assert (await _registered(browser, uri)).status_code == status


async def test_without_sign_in_only_check_item_is_offered() -> None:
    async with mcp_session(create_app(admin_enabled=False)) as session:
        tools = await session.list_tools()

    assert [t.name for t in tools.tools] == ["check_item"]


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"google_client_secret": ""}, "GOOGLE_CLIENT_SECRET"),
        ({"sign_in_key": "short"}, "SIGN_IN_KEY"),
    ],
)
def test_a_half_configured_sign_in_stops_the_server(
    changes: dict[str, str], message: str
) -> None:
    with pytest.raises(SignInConfigError, match=message):
        _ = build_sign_in(
            _settings(**changes),
            mcp_path=MCP_PATH,
            sites=lambda: load_example_sites,
            zip_points=load_zip_points,
            places=load_places,
        )


async def test_a_sign_in_code_works_once() -> None:
    login = FakeLogin()
    async with _browser(_app(login, _Clock())) as browser:
        client = (await _registered(browser, _APP_RETURN)).json()
        verifier = "v" * 43
        challenge = "7w_YNF9DSfIdPf_pRjSq646_kPr-2-o9NAl16JGghdM"
        reply = await browser.get(
            "/authorize",
            params={
                "response_type": "code",
                "client_id": client["client_id"],
                "redirect_uri": _APP_RETURN,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            },
        )
        address = reply.headers["location"]
        _ = await browser.get(address)
        _ = await _submitted(browser, address, zip=_ZIP)
        back = await browser.get(
            "/sign-in/return",
            params={"state": login.sent[0]["state"], "code": GOOD_CODE},
        )
        code = parse_qs(urlsplit(back.headers["location"]).query)["code"][0]
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client["client_id"],
            "redirect_uri": _APP_RETURN,
            "code_verifier": verifier,
        }

        first = await browser.post("/token", data=form)
        second = await browser.post("/token", data=form)

    assert (first.status_code, second.status_code) == (200, 400)
    assert "access_token" not in json.dumps(second.json())


async def test_an_apps_name_cannot_turn_the_page_around() -> None:
    app = _app(FakeLogin(), _Clock())
    async with _browser(app) as browser:
        address = await _page_address(browser, "Good\u202eapp")
        page = (await browser.get(address)).text

    assert "\u202e" not in page
    assert "<bdi>Goodapp</bdi>" in page
