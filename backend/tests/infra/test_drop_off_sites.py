"""The checked-in drop-off sites and ZIP points (D79, D80)."""

from pathlib import Path

import pytest
import yaml

from src.domain.drop_off.site import Point, kind_of_item, nearest
from src.infra.places.census_places import PlacesFileError
from src.infra.places.drop_off_sites import (
    DROP_OFF_SITES,
    load_sites,
    load_zip_points,
)


def test_a_couch_downtown_has_three_near_sites_and_a_home_pickup() -> None:
    directory = load_sites()
    kind = kind_of_item("couch", directory.kinds)
    assert kind is not None

    found = nearest(directory.sites, kind.name, load_zip_points()["80202"])

    assert len(found) == 3
    assert all(n.miles < 10 for n in found)
    assert [
        p.name
        for p in directory.pickups
        if any(a.kind == kind.name for a in p.accepts)
    ] == ["Denver Large Item Pickup"]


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
    ],
)
def test_a_bad_site_stops_the_load(
    tmp_path: Path, change: dict[str, object], message: str
) -> None:
    content = yaml.safe_load(DROP_OFF_SITES.read_text(encoding="utf-8"))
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
    assert kind_of_item(item, load_sites().kinds) is None
