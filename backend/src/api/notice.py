"""What each tool answer tells the person besides the rule: check it, where
to report it, and what is kept (D117)."""

from typing import Final

from pydantic import BaseModel

from src.config import settings

PRIVACY_ANCHOR: Final = "privacy"

_TEXT: Final = (
    "This may be wrong or out of date, so check the linked source before"
    " acting. If this answer gives no rule or place for the item, any advice"
    " on it is not from this app. Take extra care with anything hazardous,"
    " such as batteries, paint, chemicals, medicine or needles: ask the city"
    " first."
)


class NoticeWire(BaseModel):
    text: str
    # Absent on a server set up without them.
    report_url: str | None = None
    privacy_url: str | None = None


def contact_url() -> str | None:
    """The owner's contact form, unless it is no web address."""
    url = settings.contact_url
    return url if url.startswith("https://") else None


def notice() -> dict[str, object]:
    site = settings.public_url.rstrip("/")
    return NoticeWire(
        text=_TEXT,
        report_url=contact_url(),
        privacy_url=f"{site}/#{PRIVACY_ANCHOR}" if site else None,
    ).model_dump(exclude_none=True)
