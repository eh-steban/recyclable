"""How a lookup is put together from the database and the owner's files,
for whichever adapter asks: the API, the MCP server or a command."""

from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime
from functools import cache, partial
from typing import Final

from sqlalchemy.orm import Session

from src.application.answer_cache import AnswerCache
from src.application.look_up_item import LookUpItem
from src.domain.knowledge_base.material_normalizer import (
    MaterialNormalizerService,
)
from src.domain.retrieval.location_resolver import PlaceDirectory
from src.domain.retrieval.unserved_request import UnservedRequest
from src.domain.retrieval.us_places import UsPlaces
from src.infra.background import Background
from src.infra.db.repos.catch_all_repo import PgCatchAllRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.material_alias_search import PgMaterialAliasSearch
from src.infra.db.repos.material_repo import PgMaterialRepo
from src.infra.db.repos.rule_repo import PgRuleRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from src.infra.db.repos.unserved_request_repo import PgUnservedRequestRepo
from src.infra.db.session import get_engine
from src.infra.places.census_places import load_places, load_us_places


@cache
def get_place_directory() -> PlaceDirectory:
    """Colorado's places, read once; the app loads them at startup so a
    bad file stops it there (TR-19)."""
    return load_places()


@cache
def get_us_places() -> UsPlaces:
    return load_us_places()


unserved_writes: Final = Background("unserved-log")


@contextmanager
def open_look_up_item(
    cache: AnswerCache, *, record_unserved: bool = True
) -> Generator[LookUpItem]:
    """A LookUpItem on its own session, which is never committed: the
    lookup reads the knowledge base only (D57, INV-AUTH-001). The requests
    it does not serve are written to the log in the background, so no caller
    waits for that (D66, D109). A lookup no person asked for passes
    `record_unserved=False`."""
    pending = _PendingUnserved()
    with Session(get_engine()) as session:
        yield LookUpItem(
            jurisdiction_repo=PgJurisdictionRepo(session),
            rule_repo=PgRuleRepo(session),
            source_repo=PgSourceDocumentRepo(session),
            catch_all_repo=PgCatchAllRepo(session),
            place_directory=get_place_directory(),
            material_normalizer=MaterialNormalizerService(
                alias_search=PgMaterialAliasSearch(session),
                material_lookup=PgMaterialRepo(session),
            ),
            today=today,
            answer_cache=cache,
            unserved_log=pending,
            now=_now,
            us_places=get_us_places(),
        )
    if record_unserved and pending.requests:
        unserved_writes.add(partial(_record, pending.requests))


def _record(requests: Sequence[UnservedRequest]) -> None:
    with Session(get_engine()) as log, log.begin():
        repo = PgUnservedRequestRepo(log, now=_now)
        for request in requests:
            repo.record(request)


class _PendingUnserved:
    def __init__(self) -> None:
        self.requests: list[UnservedRequest] = []

    def record(self, request: UnservedRequest, /) -> None:
        self.requests.append(request)


def _now() -> datetime:
    return datetime.now(tz=UTC)


def today() -> date:
    return _now().date()
