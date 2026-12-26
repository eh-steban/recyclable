"""resolve_location: a Colorado city or ZIP read against the place
directory, to one place, several candidate places, or none."""

import pytest

from src.domain.retrieval.layered_answer import PlaceRef
from src.domain.retrieval.location_resolver import (
    DENVER_SLUG,
    PlaceDirectory,
    resolve_location,
)

DIRECTORY = PlaceDirectory.of(
    [
        ("80202", "Denver"),
        ("80012", "Aurora"),
        ("80012", "Denver"),
        ("80302", "Boulder"),
        ("81225", "Mt. Crested Butte"),
    ]
)
DENVER = PlaceRef(name="Denver", slug=DENVER_SLUG)
BOULDER = PlaceRef(name="Boulder", slug="boulder-co-us")


def test_multi_place_zip_returns_candidates() -> None:
    assert resolve_location("80012", DIRECTORY) == (
        PlaceRef(name="Aurora", slug="aurora-co-us"),
        DENVER,
    )


@pytest.mark.parametrize(
    "location",
    ["Denver, TX", "New York", "Austin, TX", "10001", "80000", "", "  "],
)
def test_place_outside_colorado_resolves_to_none(location: str) -> None:
    assert resolve_location(location, DIRECTORY) == ()


def test_colorado_city_without_stored_place_resolves() -> None:
    assert resolve_location("Boulder", DIRECTORY) == (BOULDER,)


@pytest.mark.parametrize(
    "location",
    [
        "Denver",
        "  denver  ",
        "Denver, CO",
        "Denver, Colorado",
        "City and County of Denver",
        "80202",
        " 80202 ",
        "80202-1234",
    ],
)
def test_denver_by_name_or_zip_resolves_to_its_slug(location: str) -> None:
    assert resolve_location(location, DIRECTORY) == (DENVER,)


def test_slug_hyphenates_every_run_of_other_characters() -> None:
    assert resolve_location("mt. crested butte", DIRECTORY) == (
        PlaceRef(name="Mt. Crested Butte", slug="mt-crested-butte-co-us"),
    )


def test_city_name_matches_regardless_of_case() -> None:
    assert resolve_location("AURORA", DIRECTORY) == (
        PlaceRef(name="Aurora", slug="aurora-co-us"),
    )


def test_resolved_place_keeps_the_directory_spelling() -> None:
    assert resolve_location("bOuLdEr", DIRECTORY)[0].name == "Boulder"


def test_city_of_prefix_is_dropped() -> None:
    assert resolve_location("City of Boulder", DIRECTORY) == (BOULDER,)


def test_town_of_prefix_is_dropped() -> None:
    assert resolve_location("Town of Mt. Crested Butte", DIRECTORY) == (
        PlaceRef(name="Mt. Crested Butte", slug="mt-crested-butte-co-us"),
    )


def test_internal_whitespace_collapses_before_lookup() -> None:
    assert resolve_location("Mt.   Crested  Butte", DIRECTORY) == (
        PlaceRef(name="Mt. Crested Butte", slug="mt-crested-butte-co-us"),
    )


def test_state_suffix_without_a_space_is_dropped() -> None:
    assert resolve_location("Boulder,CO", DIRECTORY) == (BOULDER,)


def test_other_state_suffix_resolves_to_none() -> None:
    assert resolve_location("Boulder, TX", DIRECTORY) == ()


def test_zip_plus_four_of_a_multi_place_zip_returns_candidates() -> None:
    assert resolve_location("80012-1234", DIRECTORY) == (
        PlaceRef(name="Aurora", slug="aurora-co-us"),
        DENVER,
    )


@pytest.mark.parametrize("location", ["8020", "8020a", "802021"])
def test_malformed_zip_resolves_to_none(location: str) -> None:
    assert resolve_location(location, DIRECTORY) == ()


def test_directory_drops_a_repeated_row() -> None:
    directory = PlaceDirectory.of([("80202", "Denver"), ("80202", "Denver")])
    assert directory.zctas == {"80202": ("Denver",)}


def test_directory_keys_names_by_their_casefold() -> None:
    directory = PlaceDirectory.of([("80202", "Denver")])
    assert directory.names == {"denver": "Denver"}


def test_directory_keeps_a_zctas_places_in_file_order() -> None:
    directory = PlaceDirectory.of([("80012", "Denver"), ("80012", "Aurora")])
    assert directory.zctas["80012"] == ("Denver", "Aurora")
