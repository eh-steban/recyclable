"""The checked-in Census place files, loaded (D62, D109, TR-19)."""

from pathlib import Path

import pytest

from src.domain.retrieval.layered_answer import PlaceRef
from src.domain.retrieval.location_resolver import resolve_location
from src.infra.places.census_places import (
    PlacesFileError,
    load_places,
    load_us_places,
)


def test_loader_reads_the_checked_in_file() -> None:
    directory = load_places()

    assert resolve_location("Denver", directory) == (
        PlaceRef(name="Denver", slug="denver-co-us"),
    )
    assert resolve_location("80202", directory) == (
        PlaceRef(name="Denver", slug="denver-co-us"),
    )
    assert len(resolve_location("80012", directory)) > 1


def test_a_city_outside_colorado_is_in_the_us_list() -> None:
    assert load_us_places().find("Austin, TX") == "Austin, TX"


def test_missing_file_raises(tmp_path: Path) -> None:
    missing = tmp_path / "places.csv"

    with pytest.raises(PlacesFileError, match="places.csv"):
        _ = load_places(missing)


@pytest.mark.parametrize("row", [",Denver,city", "80202,,city", "80202"])
def test_row_lacking_zcta_or_place_raises_naming_its_line(
    tmp_path: Path, row: str
) -> None:
    path = tmp_path / "places.csv"
    _ = path.write_text(
        f"# source\nzcta,place,kind\n80012,Aurora,city\n{row}\n",
        encoding="utf-8",
    )

    with pytest.raises(PlacesFileError, match="line 4"):
        _ = load_places(path)
