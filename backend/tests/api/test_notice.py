"""The notice each tool answer carries (D117)."""

import pytest

from src.api.notice import notice
from src.config import settings


def test_the_text_covers_errors_gaps_and_hazards() -> None:
    text = str(notice()["text"])

    assert "check the linked source" in text
    assert "not from this app" in text
    assert "hazardous" in text


def test_the_links_lead_to_the_form_and_the_privacy_section(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "contact_url", "https://forms.test/a")
    monkeypatch.setattr(settings, "public_url", "https://recyclable.test/")

    shown = notice()

    assert shown["report_url"] == "https://forms.test/a"
    assert shown["privacy_url"] == "https://recyclable.test/#privacy"


@pytest.mark.parametrize("url", ["", "javascript:alert(1)"])
def test_a_link_that_is_not_set_up_is_left_out(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "contact_url", url)
    monkeypatch.setattr(settings, "public_url", "")

    assert set(notice()) == {"text"}
