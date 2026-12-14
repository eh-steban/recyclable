"""A small Colorado place directory for tests that resolve a location."""

from src.domain.retrieval.location_resolver import PlaceDirectory


def make_place_directory() -> PlaceDirectory:
    """Denver, Boulder and Aurora; ZIP 80012 spans Aurora and Denver."""
    return PlaceDirectory.of(
        [
            ("80202", "Denver"),
            ("80012", "Aurora"),
            ("80012", "Denver"),
            ("80302", "Boulder"),
        ]
    )
