"""A Colorado city or ZIP read to its places (D22, D62).

Colorado's places and the places each ZIP's ZCTA spans come from the
Census file the infra layer loads into a `PlaceDirectory`. A place's
slug is its name lowercased and hyphenated, with `-co-us` appended; a
stored place holds the same slug.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from src.domain.retrieval.layered_answer import PlaceRef

DENVER_SLUG: str = "denver-co-us"
# The state place every Colorado place's layer sits on.
COLORADO_SLUG: str = "colorado-us"

_ZIP = re.compile(r"(\d{5})(?:-\d{4})?")
_STATE_SUFFIX = re.compile(r",\s*(?:co|colorado)$")
_NAME_PREFIX = re.compile(r"^(?:city and county of|city of|town of)\s+")
_NOT_SLUG = re.compile(r"[^a-z0-9]+")
_SPACES = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class PlaceDirectory:
    """Colorado's places by lowercased name, and each ZCTA's places in
    the file's order."""

    names: Mapping[str, str]
    zctas: Mapping[str, tuple[str, ...]]

    @classmethod
    def of(cls, rows: Iterable[tuple[str, str]]) -> PlaceDirectory:
        """From (ZCTA, place name) rows."""
        names: dict[str, str] = {}
        zctas: dict[str, dict[str, None]] = {}
        for zcta, place in rows:
            _ = names.setdefault(place.casefold(), place)
            zctas.setdefault(zcta, {})[place] = None
        return cls(
            names=names,
            zctas={zcta: tuple(places) for zcta, places in zctas.items()},
        )


def _slug(name: str) -> str:
    return _NOT_SLUG.sub("-", name.lower()).strip("-") + "-co-us"


def resolve_location(
    location: str, directory: PlaceDirectory
) -> tuple[PlaceRef, ...]:
    """The places a location names: one for a city or a ZIP within one
    place, several for a ZIP spanning places, none for anything else."""
    text = _SPACES.sub(" ", location.strip().casefold())
    zip_match = _ZIP.fullmatch(text)
    if zip_match is not None:
        names = directory.zctas.get(zip_match.group(1), ())
    else:
        text = _NAME_PREFIX.sub("", _STATE_SUFFIX.sub("", text))
        name = directory.names.get(text)
        names = () if name is None else (name,)
    return tuple(PlaceRef(name=n, slug=_slug(n)) for n in names)
