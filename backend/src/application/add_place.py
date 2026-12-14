"""AddPlace: a place enters by command, optionally beneath a parent (D40).

A new place is in the US and unsupported: this feature gives a parent
such as Colorado no pages of its own. Adding a slug already stored keeps
its id, country and supported status and sets its name, type, help link
and parent, so Denver keeps its id when it is linked beneath Colorado. A
parent that is not stored, or that is the place itself or a place beneath
it, is refused and nothing is written (TR-19).
"""

import dataclasses
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from src.domain.exceptions import EntityNotFoundError, PlaceParentLoopError
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionId,
    JurisdictionType,
    SupportedStatus,
)
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo

logger = logging.getLogger(__name__)

NEW_PLACE_COUNTRY: Final = "US"


@dataclass(frozen=True, slots=True)
class AddPlaceCommand:
    slug: str
    name: str
    type: JurisdictionType
    help_url: str
    parent_slug: str | None = None


def _now() -> datetime:
    return datetime.now(tz=UTC)


class AddPlace:
    _jurisdiction_repo: JurisdictionRepo
    _clock: Callable[[], datetime]

    def __init__(
        self,
        *,
        jurisdiction_repo: JurisdictionRepo,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._jurisdiction_repo = jurisdiction_repo
        self._clock = clock

    def execute(self, command: AddPlaceCommand) -> Jurisdiction:
        existing = self._jurisdiction_repo.find_by_slug(command.slug)
        parent_id = self._parent_id(command, existing)
        now = self._clock()
        if existing is None:
            place = Jurisdiction(
                id=self._jurisdiction_repo.next_identity(),
                name=command.name,
                slug=command.slug,
                type=command.type,
                country=NEW_PLACE_COUNTRY,
                supported_status=SupportedStatus.UNSUPPORTED,
                created_at=now,
                updated_at=now,
                help_url=command.help_url,
                parent_id=parent_id,
            )
        else:
            place = dataclasses.replace(
                existing,
                name=command.name,
                type=command.type,
                help_url=command.help_url,
                parent_id=parent_id,
                updated_at=now,
            )
        self._jurisdiction_repo.save(place)
        logger.info(
            "add_place: %s slug=%s type=%s parent=%s",
            "updated" if existing is not None else "added",
            place.slug,
            place.type,
            command.parent_slug,
        )
        return place

    def _parent_id(
        self, command: AddPlaceCommand, existing: Jurisdiction | None
    ) -> JurisdictionId | None:
        if command.parent_slug is None:
            return None
        layers = self._jurisdiction_repo.find_layers(command.parent_slug)
        if not layers:
            raise EntityNotFoundError("Jurisdiction", command.parent_slug)
        if command.parent_slug == command.slug or (
            existing is not None and existing.id in {p.id for p in layers}
        ):
            raise PlaceParentLoopError(command.slug, command.parent_slug)
        return layers[0].id
