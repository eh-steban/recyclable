"""The notice each tool answer carries (D118)."""

import pytest

from src.api.notice import notice
from src.config import settings


def test_the_notice_says_to_check_and_links_the_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "contact_url", "https://forms.test/a")
    monkeypatch.setattr(settings, "public_url", "https://recyclable.test/")

    shown = notice()

    assert "Check the linked source" in str(shown["text"])
    assert "hazardous" in str(shown["text"])
    assert "accepting its terms" in str(shown["text"])
    assert shown["terms_url"] == "https://recyclable.test/terms"
    assert shown["privacy_url"] == "https://recyclable.test/privacy"
    assert shown["report_url"] == "https://forms.test/a"


@pytest.mark.parametrize("url", ["", "javascript:alert(1)"])
def test_a_link_that_is_not_set_up_is_left_out(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "contact_url", url)
    monkeypatch.setattr(settings, "public_url", "")

    shown = notice()

    assert set(shown) == {"text"}
    # No terms page to point at.
    assert "terms" not in str(shown["text"])
