"""ReviewPlaces: the owner's review of the drop-off list (D85)."""

from collections.abc import Callable
from dataclasses import dataclass

from src.domain.drop_off.review import (
    Listing,
    PlaceChangedError,
    PlaceNotListedError,
    PlaceReview,
    PlaceReviews,
    mark_of,
)
from src.domain.drop_off.site import SiteDirectory


@dataclass(frozen=True, slots=True)
class ReviewedPlace:
    listing: Listing
    mark: str
    # The owner's last review, of what the listing said then.
    review: PlaceReview | None

    @property
    def changed(self) -> bool:
        """Whether the listing says something else since its review."""
        return self.review is not None and self.review.mark != self.mark


class ReviewPlaces:
    _directory: Callable[[], SiteDirectory]
    _reviews: PlaceReviews

    def __init__(
        self, directory: Callable[[], SiteDirectory], reviews: PlaceReviews
    ) -> None:
        self._directory = directory
        self._reviews = reviews

    def list(self) -> tuple[ReviewedPlace, ...]:
        directory, reviews = self._directory(), self._reviews.all()
        return tuple(
            ReviewedPlace(x, mark_of(x), reviews.get(x.name))
            for x in (*directory.sites, *directory.pickups)
        )

    def review(self, name: str, review: PlaceReview) -> None:
        """Raises PlaceNotListedError when the list has no such place, and
        PlaceChangedError when `review` is of another reading of it."""
        place = next((p for p in self.list() if p.listing.name == name), None)
        if place is None:
            raise PlaceNotListedError(name)
        if place.mark != review.mark:
            raise PlaceChangedError(name)
        self._reviews.put(name, review)
