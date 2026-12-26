"""An unserved request keeps the caller's city, state and ZIP, never
their street address (TR-23)."""

import pytest

from src.domain.retrieval.unserved_request import recorded_location


@pytest.mark.parametrize(
    ("location", "place", "kept"),
    [
        ("1600 Main St, Denver, CO 80202", None, "80202"),
        ("80202-1234", "Denver, CO", "Denver, CO 80202"),
        ("denver, co", "Denver, CO", "Denver, CO"),
        ("1 Main St, Austin, TX 78701", "Austin, TX", "Austin, TX 78701"),
        ("1600 Main St, Springfield", None, None),
        ("1600 Main St", None, None),
        ("14500 W Colfax Ave, Lakewood, CO 80401", None, "80401"),
        ("14500 W Colfax Ave, Lakewood", "Lakewood", "Lakewood"),
        ("10200 E Girard Ave, Aurora, CO", "Aurora", "Aurora"),
        ("West Colfax Avenue", None, None),
        ("Unit 5 14500 W Colfax Ave", None, None),
        ("Denver CO 80202-1234", None, "80202"),
        ("123 Main St, Jane Doe", None, None),
        ("12000 E 47th Ave, Denver, CO 80239", None, "80239"),
        ("12000 E 47th Ave, 80239", None, "80239"),
        ("12000 E 47th Ave", None, None),
        ("", None, None),
    ],
)
def test_street_address_keeps_only_city_state_and_zip(
    location: str, place: str | None, kept: str | None
) -> None:
    assert recorded_location(location, place) == kept
