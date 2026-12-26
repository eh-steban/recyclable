"""FastAPI dependency providers.

Each function is a FastAPI `Depends` callable that constructs and returns
an application or domain service wired with concrete infrastructure.
Tests substitute fakes via `app.dependency_overrides`.
"""

import logging
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime
from functools import cache, partial
from typing import Final

from fastapi import Depends
from sqlalchemy.orm import Session

from src.application.answer_cache import AnswerCache
from src.application.change_rule import ChangeRule
from src.application.get_jurisdiction_page import GetJurisdictionPage
from src.application.get_material_page import GetMaterialPage
from src.application.look_up_item import LookUpItem
from src.application.read_batches import ReadBatches
from src.application.register_source import RegisterSource
from src.application.review_batch import ReviewBatch
from src.application.review_candidates import ReviewCandidates
from src.application.review_places import ReviewPlaces
from src.config import settings
from src.domain.drop_off.site import SiteDirectory
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo
from src.domain.knowledge_base.material_normalizer import (
    MaterialNormalizerService,
)
from src.domain.knowledge_base.material_repo import MaterialRepo
from src.domain.knowledge_base.rule_repo import RuleRepo
from src.domain.knowledge_base.source_repo import SourceRepo
from src.domain.retrieval.location_resolver import PlaceDirectory
from src.domain.retrieval.unserved_request import UnservedRequest
from src.domain.retrieval.us_places import UsPlaces
from src.infra.background import Background
from src.infra.db.repos.candidate_repo import PgCandidateRepo
from src.infra.db.repos.catch_all_repo import PgCatchAllRepo
from src.infra.db.repos.drop_off_list_repo import PgDropOffListRepo
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.material_alias_search import PgMaterialAliasSearch
from src.infra.db.repos.material_repo import PgMaterialRepo
from src.infra.db.repos.rule_repo import PgRuleRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from src.infra.db.repos.unserved_request_repo import PgUnservedRequestRepo
from src.infra.db.session import get_engine, get_session
from src.infra.external.jev_client import TypesafeJevClient
from src.infra.places.census_places import load_places, load_us_places
from src.infra.places.drop_off_sites import DROP_OFF_SITES, load_sites
from src.infra.places.place_reviews import (
    FilePlaceReviews,
    load_reviewed_sites,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------


def get_db() -> Generator[Session]:
    """Yield a session for one request.

    Depended on with `scope="function"`, so it commits before the response
    is sent: a caller told a change is saved can rely on it.
    """
    yield from get_session()


@cache
def get_place_directory() -> PlaceDirectory:
    """Colorado's places, read once; the app loads them at startup so a
    bad file stops it there (TR-19)."""
    return load_places()


@cache
def get_us_places() -> UsPlaces:
    return load_us_places()


def drop_off_sites() -> Callable[[], SiteDirectory]:
    """The reviewed list from the owner's files, read once, or a hosted
    server's published list, read for each question (D112)."""
    if not DROP_OFF_SITES.exists():
        logger.info("drop_off_sites: reading the published list")
        return _published_drop_off_sites
    reviewed = load_reviewed_sites()
    return lambda: reviewed


def _published_drop_off_sites() -> SiteDirectory:
    with Session(get_engine()) as session:
        return PgDropOffListRepo(session).get()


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
            today=_today,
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


def _today() -> date:
    return _now().date()


# ---------------------------------------------------------------------------
# Infrastructure leaf providers
# ---------------------------------------------------------------------------


def get_jurisdiction_repo(
    session: Session = Depends(get_db, scope="function"),
) -> JurisdictionRepo:
    return PgJurisdictionRepo(session)


def get_material_repo(
    session: Session = Depends(get_db, scope="function"),
) -> MaterialRepo:
    return PgMaterialRepo(session)


def get_rule_repo(
    session: Session = Depends(get_db, scope="function"),
) -> RuleRepo:
    return PgRuleRepo(session)


def get_source_repo(
    session: Session = Depends(get_db, scope="function"),
) -> SourceRepo:
    return PgSourceDocumentRepo(session)


# ---------------------------------------------------------------------------
# Application service providers
# ---------------------------------------------------------------------------


def get_jurisdiction_page_service(
    session: Session = Depends(get_db, scope="function"),
    jurisdiction_repo: JurisdictionRepo = Depends(get_jurisdiction_repo),
    material_repo: MaterialRepo = Depends(get_material_repo),
    rule_repo: RuleRepo = Depends(get_rule_repo),
    source_repo: SourceRepo = Depends(get_source_repo),
) -> GetJurisdictionPage:
    """Provide the GetJurisdictionPage application service."""
    return GetJurisdictionPage(
        jurisdiction_repo=jurisdiction_repo,
        material_repo=material_repo,
        rule_repo=rule_repo,
        source_repo=source_repo,
        catch_all_repo=PgCatchAllRepo(session),
        material_normalizer=MaterialNormalizerService(
            alias_search=PgMaterialAliasSearch(session),
            material_lookup=material_repo,
        ),
        today=_today,
    )


def get_material_page_service(
    session: Session = Depends(get_db, scope="function"),
    jurisdiction_repo: JurisdictionRepo = Depends(get_jurisdiction_repo),
    material_repo: MaterialRepo = Depends(get_material_repo),
    rule_repo: RuleRepo = Depends(get_rule_repo),
    source_repo: SourceRepo = Depends(get_source_repo),
) -> GetMaterialPage:
    """Provide the GetMaterialPage application service."""
    return GetMaterialPage(
        jurisdiction_repo=jurisdiction_repo,
        material_repo=material_repo,
        rule_repo=rule_repo,
        source_repo=source_repo,
        catch_all_repo=PgCatchAllRepo(session),
        material_normalizer=MaterialNormalizerService(
            alias_search=PgMaterialAliasSearch(session),
            material_lookup=material_repo,
        ),
        today=_today,
    )


def get_read_batches(
    session: Session = Depends(get_db, scope="function"),
    jurisdiction_repo: JurisdictionRepo = Depends(get_jurisdiction_repo),
    material_repo: MaterialRepo = Depends(get_material_repo),
) -> ReadBatches:
    """Provide the ReadBatches application service (admin routes)."""
    return ReadBatches(
        ingestion_repo=PgIngestionRepo(session),
        jurisdiction_repo=jurisdiction_repo,
        material_repo=material_repo,
    )


def get_review_batch(
    session: Session = Depends(get_db, scope="function"),
    material_repo: MaterialRepo = Depends(get_material_repo),
    rule_repo: RuleRepo = Depends(get_rule_repo),
    source_repo: SourceRepo = Depends(get_source_repo),
) -> ReviewBatch:
    """Provide the ReviewBatch application service (admin routes)."""
    return ReviewBatch(
        ingestion_repo=PgIngestionRepo(session),
        source_repo=source_repo,
        material_repo=material_repo,
        rule_repo=rule_repo,
        catch_all_repo=PgCatchAllRepo(session),
    )


def get_change_rule(
    session: Session = Depends(get_db, scope="function"),
    jurisdiction_repo: JurisdictionRepo = Depends(get_jurisdiction_repo),
    material_repo: MaterialRepo = Depends(get_material_repo),
    rule_repo: RuleRepo = Depends(get_rule_repo),
    source_repo: SourceRepo = Depends(get_source_repo),
) -> ChangeRule:
    """Provide the ChangeRule application service (admin routes)."""
    return ChangeRule(
        ingestion_repo=PgIngestionRepo(session),
        jurisdiction_repo=jurisdiction_repo,
        source_repo=source_repo,
        material_repo=material_repo,
        rule_repo=rule_repo,
        judge=lambda: TypesafeJevClient(settings.typesafe_api_key),
        clock=lambda: datetime.now(tz=UTC),
    )


def get_review_candidates(
    session: Session = Depends(get_db, scope="function"),
    jurisdiction_repo: JurisdictionRepo = Depends(get_jurisdiction_repo),
    source_repo: SourceRepo = Depends(get_source_repo),
) -> ReviewCandidates:
    """Provide the ReviewCandidates application service (admin routes)."""
    return ReviewCandidates(
        jurisdiction_repo=jurisdiction_repo,
        candidate_repo=PgCandidateRepo(session),
        register=RegisterSource(
            jurisdiction_repo=jurisdiction_repo,
            ingestion_repo=PgIngestionRepo(session),
            source_repo=source_repo,
        ),
    )


def get_review_places() -> ReviewPlaces:
    return ReviewPlaces(load_sites, FilePlaceReviews())
