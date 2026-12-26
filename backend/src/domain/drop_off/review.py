"""The owner's review of each listed place (D85).

A review holds only for the listing as it was read: when a quote, a limit or
an address changes, the place waits for the owner again. One last marked
wrong stays withheld while it waits.
"""

import dataclasses
import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from src.domain.drop_off.site import DropOffSite, HomePickup, SiteDirectory

type Listing = DropOffSite | HomePickup


class PlaceVerdict(StrEnum):
    RIGHT = "right"
    WRONG = "wrong"


class PlaceNotListedError(LookupError):
    """No listed place has this name."""


class PlaceChangedError(ValueError):
    """The listing is not the one the owner was shown."""


@dataclass(frozen=True, slots=True)
class PlaceReview:
    verdict: PlaceVerdict
    # The listing as the owner read it; see `mark_of`.
    mark: str
    note: str | None = None


class PlaceReviews(Protocol):
    """Where the owner's reviews are kept, by place name."""

    def all(self) -> Mapping[str, PlaceReview]: ...

    def put(self, name: str, review: PlaceReview) -> None: ...


def mark_of(listing: Listing) -> str:
    """The same for a listing until what it says changes. The day its pages
    were read is left out: reading them again changes nothing by itself."""
    takes = [
        (a.kind, a.limit, a.evidence.quote, a.evidence.source, *a.only)
        for a in listing.accepts
    ]
    about = (
        (listing.address, listing.phone, listing.who, listing.fee)
        + (listing.hours, listing.point.latitude, listing.point.longitude)
        if isinstance(listing, DropOffSite)
        else (listing.place,)
    )
    said = repr((listing.name, about, takes))
    return hashlib.sha256(said.encode()).hexdigest()[:16]


def as_reviewed(
    directory: SiteDirectory, reviews: Mapping[str, PlaceReview]
) -> SiteDirectory:
    """The directory people are answered from: without the places the owner
    marked wrong, and `reviewed` once every other one is marked right."""

    def kept[T: Listing](listings: Iterable[T]) -> tuple[T, ...]:
        return tuple(
            x
            for x in listings
            if (last := reviews.get(x.name)) is None
            or last.verdict is not PlaceVerdict.WRONG
        )

    sites, pickups = kept(directory.sites), kept(directory.pickups)
    return dataclasses.replace(
        directory,
        sites=sites,
        pickups=pickups,
        reviewed=all(
            x.name in reviews and reviews[x.name].mark == mark_of(x)
            for x in (*sites, *pickups)
        ),
    )
