"""FindDropOff: sites and home pickups for an item (DO-6, DO-7, DO-9)."""

from dataclasses import replace
from datetime import date

from src.application.find_drop_off import FindDropOff
from src.domain.drop_off.site import (
    Acceptance,
    DropOffSite,
    Evidence,
    HomePickup,
    ItemKind,
    Point,
    SiteDirectory,
)

_HERE = Point(39.74, -104.99)
_EVIDENCE = Evidence("Old couches", "https://dump.test", date(2026, 12, 23))
_COUCHES = (Acceptance("furniture", _EVIDENCE),)
_USE_CASE = FindDropOff(
    lambda: SiteDirectory(
        kinds=(ItemKind("furniture", ("couch",)), ItemKind("tire", ())),
        sites=(DropOffSite("Dump", "1 Main St", _HERE, _COUCHES),),
        pickups=(HomePickup("Large Item Pickup", "Denver", _COUCHES),),
        reviewed=False,
    ),
    places_at=lambda point: {"Denver"} if point == _HERE else set(),
)


def test_a_couch_gets_the_site_and_the_citys_pickup_with_evidence() -> None:
    answer = _USE_CASE.execute("old couch", _HERE)

    [near] = answer.sites
    [offer] = answer.pickups
    assert near.site.name == "Dump"
    assert near.acceptance.evidence == _EVIDENCE
    assert offer.pickup.place == "Denver"
    assert not answer.reviewed


def test_a_person_outside_the_city_is_not_offered_its_pickup() -> None:
    aurora = Point(39.73, -104.83)

    answer = _USE_CASE.execute("couch", aurora)

    assert [n.site.name for n in answer.sites] == ["Dump"]
    assert answer.pickups == ()


def test_an_item_no_place_takes_gets_no_place() -> None:
    known, unknown = (
        _USE_CASE.execute(item, _HERE) for item in ("tire", "canoe")
    )

    assert (known.kind, known.sites, known.pickups) == ("tire", (), ())
    assert (unknown.kind, unknown.sites, unknown.pickups) == (None, (), ())


def test_a_list_published_later_answers_the_next_question() -> None:
    empty = SiteDirectory(kinds=(ItemKind("tire", ()),), sites=(), pickups=())
    dump = DropOffSite(
        "Dump", "1 Main St", _HERE, (Acceptance("tire", _EVIDENCE),)
    )
    lists = iter([empty, replace(empty, sites=(dump,))])
    use_case = FindDropOff(lambda: next(lists), places_at=lambda _: ())

    before, after = (use_case.execute("tire", _HERE) for _ in range(2))

    assert (len(before.sites), len(after.sites)) == (0, 1)
