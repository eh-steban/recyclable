import pytest

from src.domain.retrieval.us_places import UsPlaces

_PLACES = UsPlaces.of(
    [
        ("TX", "Austin"),
        ("MO", "St. Louis"),
        ("NY", "New York"),
        ("CO", "Denver"),
        ("IL", "Near"),
    ]
)


@pytest.mark.parametrize(
    ("location", "found"),
    [
        ("Austin, TX", "Austin, TX"),
        ("austin texas", "Austin, TX"),
        ("1100 Congress Ave, Austin, TX", "Austin, TX"),
        ("Austin, TX, USA", "Austin, TX"),
        ("1 Main St, Austin, TX 78701-1234", "Austin, TX"),
        ("Austin, TX, 78701", "Austin, TX"),
        ("10001", None),
        ("Saint Louis, Mo.", "St. Louis, MO"),
        ("new york new york", "New York, NY"),
        ("1100 Congress Ave, Austin", "Austin"),
        ("Texas", "TX"),
        ("TX", "TX"),
        ("Jane Doe, Texas", "TX"),
        ("Jane Doe", None),
        ("Jane Doe TX", None),
        ("West Colfax Avenue", None),
        ("near me", None),
        ("me", None),
        ("USA", None),
        ("", None),
    ],
)
def test_only_a_known_city_or_state_is_found(
    location: str, found: str | None
) -> None:
    assert _PLACES.find(location) == found
