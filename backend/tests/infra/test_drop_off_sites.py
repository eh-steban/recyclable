"""The drop-off sites and ZIP points (D79, D80)."""

from pathlib import Path

import pytest
import yaml

from src.domain.drop_off.review import PlaceReview, PlaceVerdict, mark_of
from src.domain.drop_off.site import NamedItem, Point, named_item, nearest
from src.infra.places.census_places import PlacesFileError
from src.infra.places.drop_off_sites import (
    load_sites,
    load_zip_points,
)
from src.infra.places.place_reviews import (
    FilePlaceReviews,
    load_reviewed_sites,
)
from tests.utils.places import EXAMPLE_SITES


def _named(item: str) -> NamedItem:
    named = named_item(item, load_sites().kinds)
    assert named is not None
    return named


def test_a_couch_downtown_has_three_near_sites_and_a_home_pickup() -> None:
    directory = load_sites()
    couch = _named("couch")

    found = nearest(directory.sites, couch, load_zip_points()["80202"])

    assert len(found) == 3
    assert all(n.miles < 10 for n in found)
    assert [
        p.name
        for p in directory.pickups
        if any(a.takes(couch) for a in p.accepts)
    ] == ["Denver Large Item Pickup"]


def test_a_box_spring_goes_only_where_a_page_names_box_springs() -> None:
    directory = load_sites()
    box_spring = _named("box spring")

    taking = [
        (place.name, a.evidence.quote)
        for place in (*directory.sites, *directory.pickups)
        for a in place.accepts
        if a.takes(box_spring)
    ]

    assert box_spring.kind.name == "box spring"
    assert [name for name, _ in taking] == [
        "Spring Back Colorado Mattress Recycling",
        "Denver Large Item Pickup",
    ]
    assert all("box springs" in quote for _, quote in taking)


def test_a_place_the_owner_marked_wrong_is_not_served(tmp_path: Path) -> None:
    path = tmp_path / "reviews.json"
    _ = path.write_text("{}", encoding="utf-8")
    listed = load_sites().sites[0]
    FilePlaceReviews(path).put(
        listed.name, PlaceReview(PlaceVerdict.WRONG, mark_of(listed), "Closed")
    )

    served = load_reviewed_sites(path)

    assert listed not in served.sites
    assert len(served.sites) == len(load_sites().sites) - 1


def test_a_broken_reviews_file_is_named(tmp_path: Path) -> None:
    path = tmp_path / "reviews.json"
    _ = path.write_text('{"Depot": {"verdict": "maybe"}}', encoding="utf-8")

    with pytest.raises(PlacesFileError, match="reviews.json"):
        _ = FilePlaceReviews(path).all()


@pytest.mark.parametrize(
    ("item", "quote"),
    [
        ("old couch", "Sofas"),
        ("wooden dresser", "Dressers/chests"),
        ("dining table", "Dining tables with chairs"),
        ("desk", "Household desks 48″ wide or smaller"),
        ("bookshelf", "Bookcases"),
        ("patio table", "Outdoor/patio furniture (pickup only)"),
        ("bed frame", None),
        ("recliner", None),
        ("table", None),
    ],
)
def test_habitat_takes_only_the_furniture_its_page_lists(
    item: str, quote: str | None
) -> None:
    habitat = next(s for s in load_sites().sites if "Habitat" in s.name)

    taken = habitat.acceptance_of(_named(item))

    assert (taken and taken.evidence.quote) == quote


def test_a_zip_is_placed_at_its_point() -> None:
    denver = Point(39.7392, -104.9903)

    assert load_zip_points()["80202"].miles_to(denver) < 2


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"latitude": -104.9}, "latitude"),
        ({"accepts": [{"kind": "couch", "quote": "", "source": "x"}]}, "quote"),
        (
            {
                "accepts": [
                    {"kind": "boat", "quote": "Boats", "source": "https://a.b"}
                ]
            },
            "unknown kinds",
        ),
        (
            {
                "accepts": [
                    {
                        "kind": "furniture",
                        "only": ["boat"],
                        "quote": "Boats",
                        "source": "https://a.b",
                    }
                ]
            },
            "unknown items",
        ),
    ],
)
def test_a_bad_site_stops_the_load(
    tmp_path: Path, change: dict[str, object], message: str
) -> None:
    content = yaml.safe_load(EXAMPLE_SITES.read_text(encoding="utf-8"))
    content["sites"][0].update(change)
    path = tmp_path / "sites.yaml"
    _ = path.write_text(yaml.dump(content), encoding="utf-8")

    with pytest.raises(PlacesFileError, match=message):
        _ = load_sites(path)


def test_a_missing_file_is_named(tmp_path: Path) -> None:
    with pytest.raises(PlacesFileError, match="points.csv"):
        _ = load_zip_points(tmp_path / "points.csv")


@pytest.mark.parametrize(
    "item",
    ["hair dryer", "hair brush", "phone book", "table salt", "air mattress"]
    + ["asbestos shingles", "oven cleaner", "paint stripper", "freezer bag"],
)
def test_an_item_that_only_shares_a_word_is_sent_nowhere(item: str) -> None:
    assert named_item(item, load_sites().kinds) is None
