"""Which drop-off sites take an item, and which are nearest."""

from datetime import date

import pytest

from src.domain.drop_off.site import (
    Acceptance,
    DropOffSite,
    Evidence,
    ItemKind,
    Point,
    kind_of_item,
    nearest,
)

_DENVER = Point(39.7392, -104.9903)
_KINDS = (
    ItemKind("furniture", ("couch", "sofa")),
    ItemKind("battery", ()),
    ItemKind("car battery", ("lead acid battery",)),
)


def _site(name: str, latitude: float, *kinds: str) -> DropOffSite:
    evidence = Evidence("Old couches", "https://dump.test", date(2026, 12, 23))
    return DropOffSite(
        name=name,
        address="1 Main St",
        point=Point(latitude, -104.9903),
        accepts=tuple(Acceptance(kind, evidence) for kind in kinds),
    )


@pytest.mark.parametrize(
    ("item", "kind"),
    [
        ("an old couch", "furniture"),
        ("two sofas", "furniture"),
        ("car battery", "car battery"),
        ("AA batteries", "battery"),
        ("couch in my garage", "furniture"),
        ("an old leather couch", "furniture"),
        ("box of batteries", "battery"),
        ("couch cushion foam", None),
        ("doll house sofa", None),
        ("motorcycle battery", None),
        ("swollen battery", None),
        ("battery with a swollen side", None),
        ("banana peel", None),
        ("", None),
    ],
)
def test_the_items_words_name_its_kind(item: str, kind: str | None) -> None:
    found = kind_of_item(item, _KINDS)

    assert (found and found.name) == kind


def test_only_sites_that_take_the_kind_are_offered_nearest_first() -> None:
    sites = [
        _site("far", 39.95, "furniture"),
        _site("next door", 39.74, "battery"),
        _site("near", 39.76, "furniture"),
    ]

    found = nearest(sites, "furniture", _DENVER)

    assert [n.site.name for n in found] == ["near", "far"]


def test_no_more_than_three_sites_are_offered() -> None:
    sites = [_site(str(n), 39.8 + n / 100, "furniture") for n in range(5)]

    found = nearest(sites, "furniture", _DENVER)

    assert [n.site.name for n in found] == ["0", "1", "2"]


def test_a_site_too_far_to_be_near_is_not_offered() -> None:
    durango = Point(37.2753, -107.8801)

    assert nearest([_site("a", 39.74, "furniture")], "furniture", durango) == ()


def test_distance_is_in_miles() -> None:
    boulder = Point(40.0150, -105.2705)

    assert _DENVER.miles_to(boulder) == pytest.approx(24.2, abs=0.3)
