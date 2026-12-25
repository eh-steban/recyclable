import pytest
from fastapi.testclient import TestClient

from src.config import Settings, settings
from src.main import app, create_app

_WEB_ROUTES = [
    ("POST", "/lookup"),
    ("GET", "/pages/jurisdiction/denver-co-us"),
    ("GET", "/docs"),
    ("GET", "/redoc"),
    ("GET", "/openapi.json"),
]


@pytest.mark.parametrize(("method", "path"), _WEB_ROUTES)
def test_a_server_for_mcp_alone_leaves_the_web_routes_out(
    method: str, path: str
) -> None:
    client = TestClient(create_app(admin_enabled=False, web_api_enabled=False))

    assert client.request(method, path).status_code == 404
    assert client.get("/health").status_code == 200


def test_the_web_routes_are_off_unless_switched_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("WEB_API_ENABLED", raising=False)

    assert not Settings().web_api_enabled


def test_the_served_app_follows_the_switch() -> None:
    status = TestClient(app).get("/openapi.json").status_code

    assert (status == 200) == settings.web_api_enabled
