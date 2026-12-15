"""The old answer path is retired: the web asks POST /lookup."""

from fastapi.testclient import TestClient

from src.main import create_app


def test_ask_route_is_gone() -> None:
    client = TestClient(create_app(admin_enabled=False))

    response = client.post(
        "/ask", json={"query": "aluminum can", "location": "Denver"}
    )

    assert response.status_code == 404
