"""Load the drop-off sites, a private file, and ZIP points (D79, D80)."""

import csv
from datetime import date
from pathlib import Path
from typing import ClassVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.domain.drop_off.site import (
    Acceptance,
    DropOffSite,
    Evidence,
    HomePickup,
    ItemKind,
    Point,
    SiteDirectory,
)
from src.infra.places.census_places import PlacesFileError
from src.infra.places.private_files import PRIVATE_DIR

DROP_OFF_SITES = PRIVATE_DIR / "places" / "drop_off_sites.yaml"
COLORADO_ZCTA_POINTS = Path(__file__).with_name("colorado_zcta_points.csv")


class _Entry(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class _Kind(_Entry):
    name: str = Field(min_length=1)
    called: list[str]


class _Accepts(_Entry):
    kind: str
    quote: str = Field(min_length=1)
    source: str = Field(pattern=r"^https://")
    limit: str | None = None
    only: list[str] = []


class _Site(_Entry):
    name: str = Field(min_length=1)
    address: str = Field(min_length=1)
    # Colorado's bounds: a swapped or mistyped pair falls outside them.
    latitude: float = Field(ge=36.9, le=41.1)
    longitude: float = Field(ge=-109.1, le=-102.0)
    accepts: list[_Accepts] = Field(min_length=1)
    phone: str | None = None
    who: str | None = None
    fee: str | None = None
    hours: str | None = None


class _Pickup(_Entry):
    name: str = Field(min_length=1)
    place: str = Field(min_length=1)
    accepts: list[_Accepts] = Field(min_length=1)


class _File(_Entry):
    read_on: date
    kinds: list[_Kind]
    sites: list[_Site]
    pickups: list[_Pickup]


def load_sites(path: Path = DROP_OFF_SITES) -> SiteDirectory:
    """Raises PlacesFileError naming the file and what is wrong in it."""
    try:
        file = _File.model_validate(
            yaml.safe_load(path.read_text(encoding="utf-8"))
        )
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise PlacesFileError(f"cannot read sites file {path}: {exc}") from exc
    names = [listed.name for listed in (*file.sites, *file.pickups)]
    if len(names) != len(set(names)):
        raise PlacesFileError(f"{path}: two places share a name")
    known = {kind.name: {kind.name, *kind.called} for kind in file.kinds}
    for listed in (*file.sites, *file.pickups):
        unknown = {a.kind for a in listed.accepts} - known.keys()
        if unknown:
            raise PlacesFileError(
                f"{path}: {listed.name} takes unknown kinds {sorted(unknown)}"
            )
        unnamed = {
            n for a in listed.accepts for n in a.only if n not in known[a.kind]
        }
        if unnamed:
            raise PlacesFileError(
                f"{path}: {listed.name} takes unknown items {sorted(unnamed)}"
            )

    def acceptances(accepts: list[_Accepts]) -> tuple[Acceptance, ...]:
        return tuple(
            Acceptance(
                kind=a.kind,
                evidence=Evidence(a.quote, a.source, file.read_on),
                limit=a.limit,
                only=tuple(a.only),
            )
            for a in accepts
        )

    return SiteDirectory(
        kinds=tuple(ItemKind(k.name, tuple(k.called)) for k in file.kinds),
        sites=tuple(
            DropOffSite(
                name=s.name,
                address=s.address,
                point=Point(s.latitude, s.longitude),
                accepts=acceptances(s.accepts),
                phone=s.phone,
                who=s.who,
                fee=s.fee,
                hours=s.hours,
            )
            for s in file.sites
        ),
        pickups=tuple(
            HomePickup(p.name, p.place, acceptances(p.accepts))
            for p in file.pickups
        ),
    )


def load_zip_points(path: Path = COLORADO_ZCTA_POINTS) -> dict[str, Point]:
    """Each Colorado ZIP's point. Raises PlacesFileError on a bad file."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        rows = csv.DictReader(line for line in lines if line[:1] != "#")
        return {
            row["zcta"]: Point(float(row["latitude"]), float(row["longitude"]))
            for row in rows
        }
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise PlacesFileError(f"cannot read points file {path}: {exc}") from exc
