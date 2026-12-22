"""Postgres implementation of the MaterialRepo port."""

import logging
import uuid
from collections.abc import Collection

from sqlalchemy import (
    ColumnElement,
    Select,
    SQLColumnExpression,
    func,
    select,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import (
    Material,
    MaterialAlias,
    MaterialCategory,
    MaterialId,
)
from src.infra.db.models.material import MaterialORM
from src.infra.db.models.material_alias import MaterialAliasORM
from src.infra.db.models.rule import RuleORM
from src.infra.db.repos._exceptions import translate_repo_exceptions

logger = logging.getLogger(__name__)


def _name_key(text: str) -> str:
    return " ".join(text.casefold().split())


def _sql_name_key(column: SQLColumnExpression[str]) -> ColumnElement[str]:
    """The column as `_name_key` reads text: lowercased, runs of
    whitespace made one space, trimmed."""
    return func.btrim(func.regexp_replace(func.lower(column), r"\s+", " ", "g"))


def on_place(place_id: JurisdictionId) -> Select[uuid.UUID]:
    """The ids of the materials a current rule on the place is about, and
    of their parents (INV-AUTH-002)."""
    ruled = select(RuleORM.material_id).where(
        RuleORM.jurisdiction_id == place_id.value,
        RuleORM.superseded_by.is_(None),
        RuleORM.retired_at.is_(None),
    )
    parents = select(MaterialORM.parent_id).where(
        MaterialORM.id.in_(ruled), MaterialORM.parent_id.is_not(None)
    )
    return select(MaterialORM.id).where(
        MaterialORM.id.in_(ruled) | MaterialORM.id.in_(parents)
    )


class PgMaterialRepo:
    _session: Session

    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------------
    # Port surface
    # ------------------------------------------------------------------

    def next_identity(self) -> MaterialId:
        """Mint a fresh MaterialId (application-generated UUID)."""
        return MaterialId(uuid.uuid4())

    def save(self, material: Material) -> None:
        logger.debug("saving material slug=%s", material.slug)
        parent_uuid = (
            material.parent_id.value if material.parent_id is not None else None
        )
        stmt = (
            insert(MaterialORM)
            .values(
                id=material.id.value,
                canonical_name=material.canonical_name,
                slug=material.slug,
                category=material.category.value,
                parent_id=parent_uuid,
                form=material.form,
                made_of=material.made_of,
            )
            .on_conflict_do_update(
                index_elements=["slug"],
                set_={
                    "canonical_name": material.canonical_name,
                    "category": material.category.value,
                    "parent_id": parent_uuid,
                    "form": material.form,
                    "made_of": material.made_of,
                },
                # Only update when content actually changed.
                where=(
                    (MaterialORM.canonical_name != material.canonical_name)
                    | (MaterialORM.category != material.category.value)
                    # Nullable columns: `!=` is never true from NULL.
                    | MaterialORM.parent_id.is_distinct_from(parent_uuid)
                    | MaterialORM.form.is_distinct_from(material.form)
                    | MaterialORM.made_of.is_distinct_from(material.made_of)
                ),
            )
        )
        with translate_repo_exceptions("Material", str(material.id)):
            _ = self._session.execute(stmt)

    def save_alias(self, alias: MaterialAlias) -> None:
        logger.debug(
            "saving alias material_id=%s alias=%s",
            alias.material_id,
            alias.alias,
        )
        stmt = insert(MaterialAliasORM).values(
            id=uuid.uuid4(),
            material_id=alias.material_id.value,
            alias=alias.alias,
            weight=alias.weight,
            alias_proposal_id=alias.proposal_id,
            analogy=alias.analogy,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_material_aliases_material_id_alias",
            set_={
                "alias_proposal_id": func.coalesce(
                    MaterialAliasORM.alias_proposal_id,
                    stmt.excluded.alias_proposal_id,
                ),
                # The stored alias takes this approval's mark (TR-15).
                "analogy": stmt.excluded.analogy,
            },
        )
        with translate_repo_exceptions(
            "MaterialAlias", f"{alias.material_id}:{alias.alias}"
        ):
            _ = self._session.execute(stmt)

    def find_by_id(self, material_id: MaterialId) -> Material | None:
        logger.debug("find_by_id material_id=%s", material_id)
        row = self._session.get(MaterialORM, material_id.value)
        if row is None:
            return None
        return self._to_domain(row)

    def find_by_slug(self, slug: str) -> Material | None:
        logger.debug("find_by_slug slug=%s", slug)
        stmt = select(MaterialORM).where(MaterialORM.slug == slug)
        row = self._session.execute(stmt).scalar_one_or_none()
        if row is None:
            return None
        return self._to_domain(row)

    def find_aliases_for(self, material_id: MaterialId) -> list[MaterialAlias]:
        logger.debug("find_aliases_for material_id=%s", material_id)
        stmt = select(MaterialAliasORM).where(
            MaterialAliasORM.material_id == material_id.value
        )
        rows = self._session.execute(stmt).scalars().all()
        return [self._alias_to_domain(row) for row in rows]

    def all_materials(self) -> list[Material]:
        logger.debug("all_materials")
        stmt = select(MaterialORM)
        rows = self._session.execute(stmt).scalars().all()
        return [self._to_domain(row) for row in rows]

    def find_by_name(self, text: str) -> list[Material]:
        logger.debug("find_by_name text=%r", text)
        key = _name_key(text)
        if not key:
            return []
        aliased = select(MaterialAliasORM.material_id).where(
            _sql_name_key(MaterialAliasORM.alias) == key
        )
        stmt = (
            select(MaterialORM)
            .where(
                (_sql_name_key(MaterialORM.canonical_name) == key)
                | MaterialORM.id.in_(aliased)
            )
            .order_by(MaterialORM.slug)
        )
        rows = self._session.execute(stmt).scalars().all()
        return [self._to_domain(row) for row in rows]

    def find_with_current_rule(self) -> list[Material]:
        logger.debug("find_with_current_rule")
        current = select(RuleORM.material_id).where(
            RuleORM.superseded_by.is_(None), RuleORM.retired_at.is_(None)
        )
        stmt = (
            select(MaterialORM)
            .where(MaterialORM.id.in_(current))
            .order_by(MaterialORM.slug)
        )
        rows = self._session.execute(stmt).scalars().all()
        return [self._to_domain(row) for row in rows]

    def find_on_place(self, place_id: JurisdictionId) -> list[Material]:
        logger.debug("find_on_place place_id=%s", place_id)
        stmt = (
            select(MaterialORM)
            .where(MaterialORM.id.in_(on_place(place_id)))
            .order_by(MaterialORM.slug)
        )
        rows = self._session.execute(stmt).scalars().all()
        return [self._to_domain(row) for row in rows]

    def find_aliases_of(
        self, material_ids: Collection[MaterialId]
    ) -> list[MaterialAlias]:
        logger.debug("find_aliases_of materials=%d", len(material_ids))
        if not material_ids:
            return []
        stmt = (
            select(MaterialAliasORM)
            .where(
                MaterialAliasORM.material_id.in_(
                    [m.value for m in material_ids]
                )
            )
            .order_by(MaterialAliasORM.alias)
        )
        rows = self._session.execute(stmt).scalars().all()
        return [self._alias_to_domain(row) for row in rows]

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _to_domain(row: MaterialORM) -> Material:
        return Material(
            id=MaterialId(row.id),
            canonical_name=row.canonical_name,
            slug=row.slug,
            category=MaterialCategory(row.category),
            parent_id=(
                MaterialId(row.parent_id) if row.parent_id is not None else None
            ),
            form=row.form,
            made_of=row.made_of,
        )

    @staticmethod
    def _alias_to_domain(row: MaterialAliasORM) -> MaterialAlias:
        return MaterialAlias(
            material_id=MaterialId(row.material_id),
            alias=row.alias,
            weight=row.weight,
            proposal_id=row.alias_proposal_id,
            analogy=row.analogy,
        )
