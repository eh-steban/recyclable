"""RegisteredSource: an address the owner registered for ingestion."""

import re
import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import override

from src.domain.knowledge_base.jurisdiction import JurisdictionId

_PAGE_RANGE = re.compile(r"(?P<first>[1-9]\d*)(?:-(?P<last>[1-9]\d*))?")


@dataclass(frozen=True, slots=True)
class RegisteredSourceId:
    value: uuid.UUID

    @override
    def __str__(self) -> str:
        return str(self.value)


class SourceLayer(StrEnum):
    STATE = "state"
    LOCAL = "local"


def _check_pages(pages: str) -> None:
    match = _PAGE_RANGE.fullmatch(pages)
    last = match and match.group("last")
    if match is None or (last and int(last) < int(match.group("first"))):
        raise ValueError(
            "pages must be a page or an ascending range like 102-106,"
            + f" got: {pages!r}"
        )


def page_numbers(pages: str) -> range:
    """The 1-based page numbers a range like 102-106 names."""
    _check_pages(pages)
    first, _, last = pages.partition("-")
    return range(int(first), int(last or first) + 1)


@dataclass(frozen=True, slots=True)
class RegisteredSource:
    """An address, its place, its layer and its region (D12).

    `region` names the larger place the registered place sits in; the
    extraction prompt joins it to the place's name ("City and County of
    Denver, Colorado"), since a jurisdiction holds no state of its own.
    `pages` limits a PDF to the pages to read. `drop_off` marks a page
    about a site people take their recycling to, not one collected at the
    curb; a page often does not say which it is (D67). `in_columns` marks a
    PDF whose lists stand side by side (D69).
    """

    id: RegisteredSourceId
    url: str
    jurisdiction_id: JurisdictionId
    layer: SourceLayer
    region: str
    pages: str | None = None
    drop_off: bool = False
    in_columns: bool = False

    def __post_init__(self) -> None:
        if not self.url.startswith(("http://", "https://")):
            raise ValueError(f"url must be http or https, got: {self.url!r}")
        if not self.region.strip():
            raise ValueError("region must be non-empty")
        if self.pages is not None:
            _check_pages(self.pages)
