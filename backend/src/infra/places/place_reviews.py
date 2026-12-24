"""The owner's reviews of the drop-off list, in a file checked in beside it
(D85), so the reviews reach the served app, which has no admin page."""

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, RootModel, ValidationError

from src.domain.drop_off.review import PlaceReview, PlaceVerdict, as_reviewed
from src.domain.drop_off.site import SiteDirectory
from src.infra.places.census_places import PlacesFileError
from src.infra.places.drop_off_sites import load_sites

DROP_OFF_REVIEWS = Path(__file__).with_name("drop_off_reviews.json")


class _Review(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    verdict: PlaceVerdict
    mark: str
    note: str | None = None


class _Reviews(RootModel[dict[str, _Review]]):
    pass


class FilePlaceReviews:
    _path: Path

    def __init__(self, path: Path = DROP_OFF_REVIEWS) -> None:
        self._path = path

    def all(self) -> Mapping[str, PlaceReview]:
        """Raises PlacesFileError when the file cannot be read."""
        try:
            found = _Reviews.model_validate_json(self._path.read_bytes())
        except (OSError, ValidationError) as exc:
            raise PlacesFileError(
                f"cannot read reviews file {self._path}: {exc}"
            ) from exc
        return {
            name: PlaceReview(r.verdict, r.mark, r.note)
            for name, r in found.root.items()
        }

    def put(self, name: str, review: PlaceReview) -> None:
        kept = {**self.all(), name: review}
        content = {
            key: {"verdict": r.verdict, "mark": r.mark, "note": r.note}
            for key, r in sorted(kept.items())
        }
        # Replaced whole, so a stop midway leaves the old reviews.
        draft = self._path.with_suffix(".tmp")
        _ = draft.write_text(
            json.dumps(content, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        os.replace(draft, self._path)


def load_reviewed_sites(path: Path = DROP_OFF_REVIEWS) -> SiteDirectory:
    """The checked-in sites as people are answered from them."""
    return as_reviewed(load_sites(), FilePlaceReviews(path).all())
