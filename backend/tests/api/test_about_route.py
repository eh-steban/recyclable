from fastapi.testclient import TestClient

from src.infra.db.repos.unserved_request_repo import UNSERVED_RETENTION
from src.main import create_app


def test_the_root_says_what_the_server_is_and_what_it_keeps() -> None:
    client = TestClient(create_app(admin_enabled=False))

    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "/mcp" in response.text
    assert f"{UNSERVED_RETENTION.days} days" in response.text
    assert "github.com/eh-steban/recyclable/issues" in response.text
