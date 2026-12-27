import pytest
from fastapi.testclient import TestClient

from src.config import settings
from src.infra.db.repos.unserved_request_repo import UNSERVED_RETENTION
from src.main import create_app


def _page(path: str = "/") -> str:
    response = TestClient(create_app(admin_enabled=False)).get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    return response.text


def test_the_root_says_what_it_is_and_links_the_terms_and_privacy() -> None:
    page = _page()

    assert "/mcp" in page
    assert 'href="/terms"' in page
    assert 'href="/privacy"' in page


def test_the_terms_cover_errors_hazards_and_responsibility() -> None:
    page = _page("/terms")

    assert "follow the official page" in page
    assert "batteries" in page
    assert "not from\nRecyclable" in page
    assert "no guarantee" in page
    assert "is not responsible" in page
    assert 'href="/privacy"' in page


def test_the_privacy_page_says_how_long_requests_are_kept() -> None:
    page = _page("/privacy")

    assert f"{UNSERVED_RETENTION.days} days" in page
    assert 'href="/terms"' in page


@pytest.mark.parametrize("path", ["/", "/terms", "/privacy"])
def test_the_contact_form_is_linked_when_set(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "contact_url", "https://forms.test/a?b=1&c")

    assert 'href="https://forms.test/a?b=1&amp;c"' in _page(path)


def test_sign_in_is_explained_only_where_it_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "public_url", "")
    without = _page("/privacy")
    monkeypatch.setattr(settings, "public_url", "https://recyclable.test")

    assert "Google" not in without
    assert "Google" in _page("/privacy")


@pytest.mark.parametrize("url", ["", "javascript:alert(1)"])
def test_no_contact_is_shown_without_a_web_address(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "contact_url", url)

    assert "Contact" not in _page()
