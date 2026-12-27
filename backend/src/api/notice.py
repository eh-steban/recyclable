"""What each tool answer tells the person besides the rule: check it, and
where the terms, the privacy page and the contact form are (D118)."""

from typing import Final

from pydantic import BaseModel

from src.config import settings

TERMS_PATH: Final = "/terms"
PRIVACY_PATH: Final = "/privacy"

_CHECK: Final = (
    "Check the linked source before acting, and ask your city about anything"
    " hazardous."
)
_TERMS: Final = " Using Recyclable means accepting its terms."


class NoticeWire(BaseModel):
    text: str
    # Absent on a server set up without them.
    terms_url: str | None = None
    privacy_url: str | None = None
    report_url: str | None = None


def contact_url() -> str | None:
    """The owner's contact form, unless it is no web address."""
    url = settings.contact_url
    return url if url.startswith("https://") else None


def notice() -> dict[str, object]:
    site = settings.public_url.rstrip("/")
    return NoticeWire(
        text=_CHECK + _TERMS if site else _CHECK,
        terms_url=f"{site}{TERMS_PATH}" if site else None,
        privacy_url=f"{site}{PRIVACY_PATH}" if site else None,
        report_url=contact_url(),
    ).model_dump(exclude_none=True)
