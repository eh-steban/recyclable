"""FindDropOff: the nearest places that take an item the carts do not.

Read-only, over a reviewed list; the person's point is used for the
distances and kept nowhere (D79).
"""

from collections.abc import Callable, Collection
from dataclasses import dataclass

from src.domain.drop_off.site import (
    Acceptance,
    HomePickup,
    NearbySite,
    Point,
    SiteDirectory,
    named_item,
    nearest,
)


@dataclass(frozen=True, slots=True)
class PickupOffer:
    pickup: HomePickup
    acceptance: Acceptance


@dataclass(frozen=True, slots=True)
class DropOffAnswer:
    # The kind of item the words name; None when no listed kind fits.
    kind: str | None
    sites: tuple[NearbySite, ...]
    pickups: tuple[PickupOffer, ...]
    reviewed: bool


class FindDropOff:
    _directory: Callable[[], SiteDirectory]
    _places_at: Callable[[Point], Collection[str]]

    def __init__(
        self,
        directory: Callable[[], SiteDirectory],
        places_at: Callable[[Point], Collection[str]],
    ) -> None:
        """`directory` is read for each question, so a list published while
        the server runs is used at once (D112). `places_at` names the cities
        a point may be in."""
        self._directory = directory
        self._places_at = places_at

    def execute(self, item: str, person: Point) -> DropOffAnswer:
        directory = self._directory()
        named = named_item(item, directory.kinds)
        if named is None:
            return DropOffAnswer(None, (), (), directory.reviewed)
        places = self._places_at(person)
        return DropOffAnswer(
            kind=named.kind.name,
            sites=nearest(directory.sites, named, person),
            pickups=tuple(
                PickupOffer(pickup, acceptance)
                for pickup in directory.pickups
                if pickup.place in places
                for acceptance in pickup.accepts
                if acceptance.takes(named)
            ),
            reviewed=directory.reviewed,
        )
