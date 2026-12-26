"""A drop-off site, what it takes, and which are nearest.

A site is offered for an item only when a published page names that kind of
item, so each acceptance carries its own quote and source (D80).
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Final

from src.domain.knowledge_base.taxonomy import singular
from src.domain.knowledge_base.words import words_of

NEAREST_CAP: Final = 3
# Farther than this is no answer to "where near me".
MAX_MILES: Final = 50
_EARTH_RADIUS_MILES: Final = 3958.8


@dataclass(frozen=True, slots=True)
class Point:
    latitude: float
    longitude: float

    def miles_to(self, other: Point) -> float:
        """The straight-line distance, over the earth's surface."""
        here, there = math.radians(self.latitude), math.radians(other.latitude)
        turn = math.radians(other.longitude - self.longitude)
        half = (
            math.sin((there - here) / 2) ** 2
            + math.cos(here) * math.cos(there) * math.sin(turn / 2) ** 2
        )
        return 2 * _EARTH_RADIUS_MILES * math.asin(math.sqrt(half))


@dataclass(frozen=True, slots=True)
class ItemKind:
    """One kind of bulky or hazardous item, and what people call it."""

    name: str
    called: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NamedItem:
    """An item by the listed name it was asked about under."""

    kind: ItemKind
    name: str


@dataclass(frozen=True, slots=True)
class Evidence:
    quote: str
    source: str
    read_on: date


@dataclass(frozen=True, slots=True)
class Acceptance:
    kind: str
    evidence: Evidence
    # What must be true of the item or the visit ("good condition only").
    limit: str | None = None
    # The names of the kind it holds for; every one when empty.
    only: tuple[str, ...] = ()

    def takes(self, item: NamedItem) -> bool:
        return self.kind == item.kind.name and (
            not self.only or item.name in self.only
        )


@dataclass(frozen=True, slots=True)
class DropOffSite:
    name: str
    address: str
    point: Point
    accepts: tuple[Acceptance, ...]
    phone: str | None = None
    who: str | None = None
    fee: str | None = None
    hours: str | None = None

    def acceptance_of(self, item: NamedItem) -> Acceptance | None:
        return next((a for a in self.accepts if a.takes(item)), None)


@dataclass(frozen=True, slots=True)
class HomePickup:
    """A city service that collects the item from the person's home."""

    name: str
    place: str
    accepts: tuple[Acceptance, ...]


@dataclass(frozen=True, slots=True)
class SiteDirectory:
    kinds: tuple[ItemKind, ...]
    sites: tuple[DropOffSite, ...]
    pickups: tuple[HomePickup, ...]
    # Whether the owner has marked every place right (D85).
    reviewed: bool = False


@dataclass(frozen=True, slots=True)
class NearbySite:
    site: DropOffSite
    acceptance: Acceptance
    miles: float


# Words that may stand before an item's name and leave it the same kind. Any
# other makes it another thing: a "hair dryer" is no large appliance, and
# "asbestos shingles" are not what a page on shingles means.
_DESCRIBES: Final = frozenset(
    {
        "a",
        "aa",
        "aaa",
        "all",
        "an",
        "and",
        "any",
        "bag",
        "big",
        "black",
        "box",
        "broken",
    }
    | {"brown", "bucket", "bulky", "can", "clean", "dead", "dining", "dirty"}
    | {"empty", "extra", "few", "flat", "full", "gallon", "garden", "glass"}
    | {"half", "heavy", "junk", "king", "kitchen", "large", "latex", "leather"}
    | {"leftover", "lot", "lots", "metal", "my", "new", "of", "office", "old"}
    | {"oil", "our", "pair", "pile", "queen", "ripped", "screen", "set"}
    | {"single", "small", "smart", "some", "stained", "that", "the", "these"}
    | {"this", "those", "torn", "twin", "unwanted", "used", "white", "wood"}
    | {"wooden", "worn", "one", "two", "three", "four", "five", "six"}
)
# Where a phrase says only where the item is ("couch in my garage").
_WHERE: Final = frozenset({"at", "from", "in", "near", "on"})
# Said anywhere, these make it something a page must name.
_HAZARDS: Final = frozenset(
    {"asbestos", "contaminated", "damaged", "leaking", "lithium", "moldy"}
    | {"puffy", "swollen", "treated"}
    | {"bedbug", "bug", "infested", "rain", "soaked", "wet"}
)


def named_item(item: str, kinds: Iterable[ItemKind]) -> NamedItem | None:
    """The kind and name the item is called by, the longest name winning ("car
    battery" over "battery"); None when its other words may make it
    something else, since a wrong place costs the person a trip."""
    words = tuple(singular(w) for w in words_of(item))
    if not _HAZARDS.isdisjoint(words):
        return None
    end = next((i for i, w in enumerate(words) if w in _WHERE), len(words))
    called = words[:end]
    best: tuple[int, NamedItem] | None = None
    for kind in kinds:
        for name in (kind.name, *kind.called):
            named = tuple(singular(w) for w in words_of(name))
            before = called[: len(called) - len(named)]
            if (
                called[len(before) :] == named
                and all(w in _DESCRIBES or w.isdigit() for w in before)
                and (best is None or len(named) > best[0])
            ):
                best = len(named), NamedItem(kind, name)
    return None if best is None else best[1]


def nearest(
    sites: Iterable[DropOffSite], item: NamedItem, person: Point
) -> tuple[NearbySite, ...]:
    """The closest sites known to take the item, nearest first."""
    taking = [
        NearbySite(site, acceptance, miles)
        for site in sites
        if (acceptance := site.acceptance_of(item)) is not None
        and (miles := person.miles_to(site.point)) <= MAX_MILES
    ]
    return tuple(sorted(taking, key=lambda n: n.miles)[:NEAREST_CAP])
