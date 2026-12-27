import pytest
from fastapi.testclient import TestClient

from src.config import settings
from src.infra.db.repos.unserved_request_repo import UNSERVED_RETENTION
from src.main import create_app


def _page() -> str:
    response = TestClient(create_app(admin_enabled=False)).get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    return response.text


def test_the_root_says_what_the_server_is_and_what_it_keeps() -> None:
    page = _page()

    assert "/mcp" in page
    assert f"{UNSERVED_RETENTION.days} days" in page


def test_the_root_tells_people_to_check_the_source() -> None:
    page = _page()

    assert "official page" in page
    assert "batteries" in page
    # The tools' notice links here.
    assert 'id="privacy"' in page


def test_the_contact_form_is_linked_when_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "contact_url", "https://forms.test/a?b=1&c")

    assert 'href="https://forms.test/a?b=1&amp;c"' in _page()


def test_sign_in_is_explained_only_where_it_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "public_url", "")
    without = _page()
    monkeypatch.setattr(settings, "public_url", "https://recyclable.test")

    assert "Google" not in without
    assert "Google" in _page()


@pytest.mark.parametrize("url", ["", "javascript:alert(1)"])
def test_no_contact_is_shown_without_a_web_address(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "contact_url", url)

    assert "Contact" not in _page()
