"""AddPlace: a place enters by command, optionally beneath a parent (D40)."""

import pytest

from src.application.add_place import AddPlace, AddPlaceCommand
from src.domain.exceptions import EntityNotFoundError, PlaceParentLoopError
from src.domain.knowledge_base.jurisdiction import (
    JurisdictionType,
    SupportedStatus,
)
from tests.utils.builders.knowledge_base import make_jurisdiction
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo


def _colorado_command(parent: str | None = None) -> AddPlaceCommand:
    return AddPlaceCommand(
        slug="colorado-us",
        name="Colorado",
        type=JurisdictionType.STATE,
        help_url="https://cdphe.colorado.gov/recycling",
        parent_slug=parent,
    )


def test_a_new_place_is_stored_unsupported_in_the_us(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    added = AddPlace(jurisdiction_repo=mem_jurisdiction_repo).execute(
        _colorado_command()
    )

    stored = mem_jurisdiction_repo.find_by_slug("colorado-us")
    assert stored == added
    assert stored is not None
    assert stored.name == "Colorado"
    assert stored.type is JurisdictionType.STATE
    assert stored.country == "US"
    assert stored.supported_status is SupportedStatus.UNSUPPORTED
    assert stored.parent_id is None


def test_an_existing_slug_keeps_its_id_and_support_and_takes_the_parent(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    denver = make_jurisdiction(
        slug="denver-co-us",
        name="Denver",
        supported_status=SupportedStatus.SUPPORTED,
    )
    mem_jurisdiction_repo.save(denver)
    use_case = AddPlace(jurisdiction_repo=mem_jurisdiction_repo)
    colorado = use_case.execute(_colorado_command())

    _ = use_case.execute(
        AddPlaceCommand(
            slug="denver-co-us",
            name="City and County of Denver",
            type=JurisdictionType.CITY,
            help_url="https://denvergov.org/recycle-help",
            parent_slug="colorado-us",
        )
    )

    stored = mem_jurisdiction_repo.find_by_slug("denver-co-us")
    assert stored is not None
    assert stored.id == denver.id
    assert stored.name == "City and County of Denver"
    assert stored.supported_status is SupportedStatus.SUPPORTED
    assert stored.parent_id == colorado.id


def test_an_unknown_parent_is_refused_and_nothing_is_written(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    with pytest.raises(EntityNotFoundError):
        _ = AddPlace(jurisdiction_repo=mem_jurisdiction_repo).execute(
            _colorado_command(parent="united-states")
        )

    assert mem_jurisdiction_repo.find_by_slug("colorado-us") is None


def test_a_place_cannot_be_its_own_parent(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    use_case = AddPlace(jurisdiction_repo=mem_jurisdiction_repo)
    colorado = use_case.execute(_colorado_command())

    with pytest.raises(PlaceParentLoopError):
        _ = use_case.execute(_colorado_command(parent="colorado-us"))

    assert mem_jurisdiction_repo.find_by_slug("colorado-us") == colorado


def test_a_place_cannot_sit_beneath_a_place_beneath_it(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    use_case = AddPlace(jurisdiction_repo=mem_jurisdiction_repo)
    colorado = use_case.execute(_colorado_command())
    _ = use_case.execute(
        AddPlaceCommand(
            slug="denver-co-us",
            name="City and County of Denver",
            type=JurisdictionType.CITY,
            help_url="https://denvergov.org/recycle-help",
            parent_slug="colorado-us",
        )
    )

    with pytest.raises(PlaceParentLoopError):
        _ = use_case.execute(_colorado_command(parent="denver-co-us"))

    assert mem_jurisdiction_repo.find_by_slug("colorado-us") == colorado


def test_a_place_s_layers_are_itself_then_its_parents(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    use_case = AddPlace(jurisdiction_repo=mem_jurisdiction_repo)
    _ = use_case.execute(_colorado_command())
    _ = use_case.execute(
        AddPlaceCommand(
            slug="denver-co-us",
            name="City and County of Denver",
            type=JurisdictionType.CITY,
            help_url="https://denvergov.org/recycle-help",
            parent_slug="colorado-us",
        )
    )

    layers = mem_jurisdiction_repo.find_layers("denver-co-us")

    assert [p.slug for p in layers] == ["denver-co-us", "colorado-us"]
    assert mem_jurisdiction_repo.find_layers("nowhere") == []


def test_stored_place_takes_the_new_help_link(
    mem_jurisdiction_repo: MemJurisdictionRepo,
) -> None:
    denver = make_jurisdiction(
        slug="denver-co-us", help_url="https://denvergov.org/old-page"
    )
    mem_jurisdiction_repo.save(denver)

    _ = AddPlace(jurisdiction_repo=mem_jurisdiction_repo).execute(
        AddPlaceCommand(
            slug="denver-co-us",
            name="City and County of Denver",
            type=JurisdictionType.CITY,
            help_url="https://denvergov.org/311",
        )
    )

    stored = mem_jurisdiction_repo.find_by_slug("denver-co-us")
    assert stored is not None
    assert stored.id == denver.id
    assert stored.help_url == "https://denvergov.org/311"
