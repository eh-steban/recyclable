"""Load the checked-in Census files: Colorado's ZCTA to place (D62), and
every US place (D109).

Each opens with one `#` line naming its source and vintage, then a
`zcta,place,kind` or `state,place` header. A ZCTA spanning several places
has one row per place.
"""

import csv
from pathlib import Path

from src.domain.retrieval.location_resolver import PlaceDirectory
from src.domain.retrieval.us_places import UsPlaces

COLORADO_ZCTA_PLACES = Path(__file__).with_name("colorado_zcta_places.csv")
US_PLACES = Path(__file__).with_name("us_places.csv")


class PlacesFileError(ValueError):
    """A places file is missing or holds a bad entry."""


def load_places(path: Path = COLORADO_ZCTA_PLACES) -> PlaceDirectory:
    """Raises PlacesFileError naming the file, and the line of a bad row
    (TR-19)."""
    return PlaceDirectory.of(_rows(path))


def load_us_places(path: Path = US_PLACES) -> UsPlaces:
    """Raises PlacesFileError as `load_places` does."""
    return UsPlaces.of(_rows(path))


def _rows(path: Path) -> list[tuple[str, str]]:
    """The first two columns of each row."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PlacesFileError(f"cannot read places file {path}: {exc}") from exc
    rows: list[tuple[str, str]] = []
    lines = text.splitlines()
    header_seen = False
    for number, row in enumerate(csv.reader(lines), start=1):
        if not row or row[0].startswith("#"):
            continue
        if not header_seen:
            header_seen = True
            continue
        area = row[0].strip()
        place = row[1].strip() if len(row) > 1 else ""
        if not area or not place:
            raise PlacesFileError(
                f"{path} line {number}: a row needs a ZCTA or state and a place"
            )
        rows.append((area, place))
    return rows
