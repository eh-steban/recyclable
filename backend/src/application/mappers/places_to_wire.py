"""Map the reviewed drop-off list to its admin wire shape."""

from collections.abc import Iterable

from src.api.schemas.admin import (
    ListedPlaceWire,
    PlaceReviewWire,
    PlacesWire,
    PlaceTakesWire,
)
from src.application.review_places import ReviewedPlace
from src.domain.drop_off.site import DropOffSite, HomePickup


def places_to_wire(places: Iterable[ReviewedPlace]) -> PlacesWire:
    return PlacesWire(places=[_place(p) for p in places])


def _place(place: ReviewedPlace) -> ListedPlaceWire:
    listing, review = place.listing, place.review
    site = listing if isinstance(listing, DropOffSite) else None
    return ListedPlaceWire(
        name=listing.name,
        mark=place.mark,
        place=listing.place if isinstance(listing, HomePickup) else None,
        address=site.address if site else None,
        phone=site.phone if site else None,
        who=site.who if site else None,
        fee=site.fee if site else None,
        hours=site.hours if site else None,
        takes=[
            PlaceTakesWire(
                kind=a.kind,
                only=list(a.only),
                limit=a.limit,
                quote=a.evidence.quote,
                source_url=a.evidence.source,
            )
            for a in listing.accepts
        ],
        review=review
        and PlaceReviewWire(verdict=review.verdict.value, note=review.note),
        changed=place.changed,
    )
