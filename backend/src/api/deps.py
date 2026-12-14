"""FastAPI dependency providers.

Each function is a FastAPI `Depends` callable that constructs and returns
an application or domain service wired with concrete infrastructure.
Tests substitute fakes via `app.dependency_overrides`.
"""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from functools import cache

from fastapi import Depends
from sqlalchemy.orm import Session

from src.application.answer_cache import AnswerCache
from src.application.answer_query import AnswerQuery
from src.application.change_rule import ChangeRule
from src.application.get_jurisdiction_page import GetJurisdictionPage
from src.application.get_material_page import GetMaterialPage
from src.application.look_up_item import LookUpItem
from src.application.read_batches import ReadBatches
from src.application.register_source import RegisterSource
from src.application.review_batch import ReviewBatch
from src.application.review_candidates import ReviewCandidates
from src.config import settings
from src.domain.audit.answer_audit_record_repo import AnswerAuditRecordRepo
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo
from src.domain.knowledge_base.material_normalizer import (
    MaterialNormalizer,
    MaterialNormalizerService,
)
from src.domain.knowledge_base.material_repo import MaterialRepo
from src.domain.knowledge_base.rule_repo import RuleRepo
from src.domain.knowledge_base.source_repo import SourceRepo
from src.domain.retrieval.location_resolver import PlaceDirectory
from src.domain.retrieval.retrieval_service import RetrievalService
from src.domain.retrieval.retrieval_service_port import RetrievalServicePort
from src.infra.db.repos.answer_audit_record_repo import PgAnswerAuditRecordRepo
from src.infra.db.repos.candidate_repo import PgCandidateRepo
from src.infra.db.repos.catch_all_repo import PgCatchAllRepo
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.material_alias_search import PgMaterialAliasSearch
from src.infra.db.repos.material_repo import PgMaterialRepo
from src.infra.db.repos.rule_repo import PgRuleRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from src.infra.db.session import get_engine, get_session
from src.infra.external.anthropic_client import AnthropicClient
from src.infra.external.jev_client import TypesafeJevClient
from src.infra.places.census_places import load_places

# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------


def get_db() -> Generator[Session]:
    """Yield a request-scoped DB session."""
    yield from get_session()


@cache
def get_place_directory() -> PlaceDirectory:
    """Colorado's places, read once; the app loads them at startup so a
    bad file stops it there (TR-19)."""
    return load_places()


@contextmanager
def open_look_up_item(cache: AnswerCache) -> Generator[LookUpItem]:
    """A LookUpItem on its own session, which is never committed: the
    lookup is read-only (D57, INV-AUTH-001). `cache` is the app's one
    answer cache, shared by every lookup (TR-20)."""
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
        )


def _today() -> date:
    return datetime.now(tz=UTC).date()


# ---------------------------------------------------------------------------
# Infrastructure leaf providers
# ---------------------------------------------------------------------------


def get_anthropic_client() -> AnthropicClient:
    """Construct the Anthropic SDK adapter (one per request)."""
    return AnthropicClient(api_key=settings.anthropic_api_key)


def get_jurisdiction_repo(
    session: Session = Depends(get_db),
) -> JurisdictionRepo:
    return PgJurisdictionRepo(session)


def get_material_repo(
    session: Session = Depends(get_db),
) -> MaterialRepo:
    return PgMaterialRepo(session)


def get_rule_repo(
    session: Session = Depends(get_db),
) -> RuleRepo:
    return PgRuleRepo(session)


def get_source_repo(
    session: Session = Depends(get_db),
) -> SourceRepo:
    return PgSourceDocumentRepo(session)


def get_audit_repo(
    session: Session = Depends(get_db),
) -> AnswerAuditRecordRepo:
    return PgAnswerAuditRecordRepo(session)


def get_material_normalizer(
    session: Session = Depends(get_db),
    material_repo: MaterialRepo = Depends(get_material_repo),
) -> MaterialNormalizer:
    """Provide a MaterialNormalizerService for the current request."""
    return MaterialNormalizerService(
        alias_search=PgMaterialAliasSearch(session),
        material_lookup=material_repo,
    )


# ---------------------------------------------------------------------------
# Domain service providers
# ---------------------------------------------------------------------------


def get_retrieval_service(
    normalizer: MaterialNormalizer = Depends(get_material_normalizer),
    rule_repo: RuleRepo = Depends(get_rule_repo),
    source_repo: SourceRepo = Depends(get_source_repo),
    anthropic: AnthropicClient = Depends(get_anthropic_client),
) -> RetrievalServicePort:
    return RetrievalService(
        material_normalizer=normalizer,
        rule_repo=rule_repo,
        source_repo=source_repo,
        retrieval_llm=anthropic,
    )


# ---------------------------------------------------------------------------
# Application service providers
# ---------------------------------------------------------------------------


def get_answer_query(
    retrieval_service: RetrievalServicePort = Depends(get_retrieval_service),
    audit_repo: AnswerAuditRecordRepo = Depends(get_audit_repo),
    jurisdiction_repo: JurisdictionRepo = Depends(get_jurisdiction_repo),
) -> AnswerQuery:
    """Provide the AnswerQuery application service."""
    return AnswerQuery(
        retrieval_service=retrieval_service,
        audit_repo=audit_repo,
        jurisdiction_repo=jurisdiction_repo,
        place_directory=get_place_directory(),
    )


def get_jurisdiction_page_service(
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
    )


def get_material_page_service(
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
    )


def get_read_batches(
    session: Session = Depends(get_db),
    jurisdiction_repo: JurisdictionRepo = Depends(get_jurisdiction_repo),
) -> ReadBatches:
    """Provide the ReadBatches application service (admin routes)."""
    return ReadBatches(
        ingestion_repo=PgIngestionRepo(session),
        jurisdiction_repo=jurisdiction_repo,
    )


def get_review_batch(
    session: Session = Depends(get_db),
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
    session: Session = Depends(get_db),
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
    session: Session = Depends(get_db),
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
