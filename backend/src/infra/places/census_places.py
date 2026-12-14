"""Load the checked-in Census ZCTA-to-place file for Colorado (D62).

The file opens with one `#` line naming its source and vintage, then a
`zcta,place,kind` header. A ZCTA spanning several places has one row
per place.
"""

import csv
from pathlib import Path

from src.domain.retrieval.location_resolver import PlaceDirectory

COLORADO_ZCTA_PLACES = Path(__file__).with_name("colorado_zcta_places.csv")


class PlacesFileError(ValueError):
    """The places file is missing or holds a row with no ZCTA or place."""


def load_places(path: Path = COLORADO_ZCTA_PLACES) -> PlaceDirectory:
    """Raises PlacesFileError naming the file, and the line of a bad row
    (TR-19)."""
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
        zcta = row[0].strip()
        place = row[1].strip() if len(row) > 1 else ""
        if not zcta or not place:
            raise PlacesFileError(
                f"{path} line {number}: a row needs a ZCTA and a place"
            )
        rows.append((zcta, place))
    return PlaceDirectory.of(rows)
