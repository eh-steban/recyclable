"""RegisterSource: record an address, its place, layer and region (D12).

Registration upserts on the address (INV-OPS-002): registering an
address again updates its place, layer, region, pages and marks and keeps
its id; a different address is a new source. An address whose source
document belongs to another place is refused, so a place's proposals
never cite another place's document. A state-layer source goes only to
a state, so its rules are the state's layer and never a city's (TR-20,
INV-PROD-002).
"""

import logging
from dataclasses import dataclass

from src.domain.exceptions import (
    EntityNotFoundError,
    SourceDocumentPlaceConflictError,
    SourceLayerPlaceError,
)
from src.domain.ingestion.ingestion_repo import IngestionRepo
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    SourceLayer,
)
from src.domain.knowledge_base.jurisdiction import JurisdictionType
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo
from src.domain.knowledge_base.source_repo import SourceRepo

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RegisterSourceCommand:
    url: str
    place_slug: str
    layer: SourceLayer
    region: str
    pages: str | None = None
    drop_off: bool = False
    in_columns: bool = False


class RegisterSource:
    _jurisdiction_repo: JurisdictionRepo
    _ingestion_repo: IngestionRepo
    _source_repo: SourceRepo

    def __init__(
        self,
        *,
        jurisdiction_repo: JurisdictionRepo,
        ingestion_repo: IngestionRepo,
        source_repo: SourceRepo,
    ) -> None:
        self._jurisdiction_repo = jurisdiction_repo
        self._ingestion_repo = ingestion_repo
        self._source_repo = source_repo

    def execute(self, command: RegisterSourceCommand) -> RegisteredSource:
        place = self._jurisdiction_repo.find_by_slug(command.place_slug)
        if place is None:
            raise EntityNotFoundError("Jurisdiction", command.place_slug)
        if (
            command.layer is SourceLayer.STATE
            and place.type is not JurisdictionType.STATE
        ):
            raise SourceLayerPlaceError(command.url, place.slug, place.type)
        document = self._source_repo.find_by_url(command.url)
        if document is not None and document.jurisdiction_id != place.id:
            owner = self._jurisdiction_repo.find_by_id(document.jurisdiction_id)
            raise SourceDocumentPlaceConflictError(
                command.url,
                owner.name if owner is not None else "another place",
                place.name,
            )
        existing = self._ingestion_repo.find_registered_source_by_url(
            command.url
        )
        source = RegisteredSource(
            id=(
                existing.id
                if existing is not None
                else self._ingestion_repo.next_registered_source_id()
            ),
            url=command.url,
            jurisdiction_id=place.id,
            layer=command.layer,
            region=command.region,
            pages=command.pages,
            drop_off=command.drop_off,
            in_columns=command.in_columns,
        )
        self._ingestion_repo.save_registered_source(source)
        logger.info(
            "register_source: %s url=%s place=%s layer=%s",
            "updated" if existing is not None else "registered",
            source.url,
            place.slug,
            source.layer,
        )
        return source
