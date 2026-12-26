"""Wire shapes for `find_drop_off` (D78, D80)."""

from datetime import date
from typing import Literal

from pydantic import BaseModel


class EvidenceWire(BaseModel):
    quote: str
    source: str
    read_on: date


class SiteWire(BaseModel):
    name: str
    address: str
    straight_line_miles: float
    evidence: EvidenceWire
    limit: str | None
    who: str | None
    fee: str | None
    hours: str | None
    phone: str | None


class PickupWire(BaseModel):
    name: str
    place: str
    # A ZIP may span several cities, so it never settles this alone.
    who: str
    evidence: EvidenceWire
    limit: str | None


class DropOffWire(BaseModel):
    kind: Literal["drop_off_places"] = "drop_off_places"
    item_kind: str | None
    # Whether a person has checked the list of places against its sources.
    reviewed: bool
    home_pickups: list[PickupWire]
    places: list[SiteWire]


class SignInNeededWire(BaseModel):
    """The tool's error for a call with no valid sign-in."""

    error: Literal["sign_in_needed"] = "sign_in_needed"
