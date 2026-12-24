"""What the owner's review of a listed place does to answers (D85)."""

from dataclasses import replace
from datetime import date

from src.domain.drop_off.review import (
    PlaceReview,
    PlaceVerdict,
    as_reviewed,
    mark_of,
)
from src.domain.drop_off.site import (
    Acceptance,
    DropOffSite,
    Evidence,
    Point,
    SiteDirectory,
)

_TAKES = Acceptance(
    "mattress", Evidence("Mattresses", "https://a.example", date(2026, 12, 23))
)
_DEPOT = DropOffSite("Depot", "1 Main St", Point(39.7, -105.0), (_TAKES,))
_YARD = replace(_DEPOT, name="Yard")
_LIST = SiteDirectory(kinds=(), sites=(_DEPOT, _YARD), pickups=())


def _marked(verdict: PlaceVerdict, site: DropOffSite) -> PlaceReview:
    return PlaceReview(verdict, mark_of(site))


def test_the_list_is_reviewed_once_every_place_is_marked_right() -> None:
    one = {"Depot": _marked(PlaceVerdict.RIGHT, _DEPOT)}
    both = {**one, "Yard": _marked(PlaceVerdict.RIGHT, _YARD)}

    assert not as_reviewed(_LIST, one).reviewed
    assert as_reviewed(_LIST, both).reviewed


def test_a_place_marked_wrong_is_offered_to_nobody() -> None:
    reviews = {
        "Depot": _marked(PlaceVerdict.WRONG, _DEPOT),
        "Yard": _marked(PlaceVerdict.RIGHT, _YARD),
    }

    served = as_reviewed(_LIST, reviews)

    assert served.sites == (_YARD,)
    assert served.reviewed


def _limited(site: DropOffSite) -> SiteDirectory:
    takes = replace(_TAKES, limit="two a day")
    return replace(_LIST, sites=(replace(site, accepts=(takes,)),))


def test_a_place_changed_since_it_was_right_is_unreviewed() -> None:
    reviews = {"Depot": _marked(PlaceVerdict.RIGHT, _DEPOT)}

    served = as_reviewed(_limited(_DEPOT), reviews)

    assert len(served.sites) == 1
    assert not served.reviewed


def test_a_place_changed_since_it_was_wrong_stays_withheld() -> None:
    reviews = {"Depot": _marked(PlaceVerdict.WRONG, _DEPOT)}

    assert as_reviewed(_limited(_DEPOT), reviews).sites == ()


def test_reading_the_same_page_again_keeps_the_review() -> None:
    evidence = replace(_TAKES.evidence, read_on=date(2027, 3, 1))
    again = replace(_DEPOT, accepts=(replace(_TAKES, evidence=evidence),))

    assert mark_of(again) == mark_of(_DEPOT)
