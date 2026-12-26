"""A drop-off list as JSON, to publish it and read it back (D112)."""

from typing import Final, cast

from pydantic import TypeAdapter

from src.domain.drop_off.site import SiteDirectory

_DIRECTORY: Final = TypeAdapter(SiteDirectory)


def to_json(directory: SiteDirectory) -> dict[str, object]:
    return cast(
        dict[str, object], _DIRECTORY.dump_python(directory, mode="json")
    )


def from_json(content: object) -> SiteDirectory:
    return _DIRECTORY.validate_python(content)
