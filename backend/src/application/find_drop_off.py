"""FindDropOff: the nearest places that take an item the carts do not.

Read-only, over checked-in lists; the person's point is used for the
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
    _directory: SiteDirectory
    _places_at: Callable[[Point], Collection[str]]

    def __init__(
        self,
        directory: SiteDirectory,
        places_at: Callable[[Point], Collection[str]],
    ) -> None:
        """`places_at` names the cities a point may be in."""
        self._directory = directory
        self._places_at = places_at

    def execute(self, item: str, person: Point) -> DropOffAnswer:
        named = named_item(item, self._directory.kinds)
        if named is None:
            return DropOffAnswer(None, (), (), self._directory.reviewed)
        places = self._places_at(person)
        return DropOffAnswer(
            kind=named.kind.name,
            sites=nearest(self._directory.sites, named, person),
            pickups=tuple(
                PickupOffer(pickup, acceptance)
                for pickup in self._directory.pickups
                if pickup.place in places
                for acceptance in pickup.accepts
                if acceptance.takes(named)
            ),
            reviewed=self._directory.reviewed,
        )
