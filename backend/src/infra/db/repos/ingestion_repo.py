"""Postgres implementation of the IngestionRepo port."""

import logging
import uuid
from collections.abc import Mapping, Sequence
from typing import Final, cast

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.domain.ingestion.extraction_llm import StepKind
from src.domain.ingestion.jev import JevAnswer, JevRead
from src.domain.ingestion.proposals import (
    AliasProposal,
    AliasProposalState,
    BatchOrigin,
    BatchState,
    CatchAllProposal,
    IngestionBatch,
    IngestionBatchId,
    ParentMaterialProposal,
    ProposalState,
    ProposedStep,
    RuleProposal,
    RuleProposalState,
    RunState,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    RegisteredSourceId,
    SourceLayer,
)
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition, RuleId
from src.infra.db.models.ingestion import (
    AliasProposalORM,
    CatchAllProposalORM,
    IngestionBatchORM,
    ParentMaterialProposalORM,
    RegisteredSourceORM,
    RuleProposalORM,
)
from src.infra.db.repos._exceptions import translate_repo_exceptions

logger = logging.getLogger(__name__)

type _ProposalORM = (
    RuleProposalORM
    | AliasProposalORM
    | ParentMaterialProposalORM
    | CatchAllProposalORM
)


def _steps_to_json(
    steps: Sequence[ProposedStep],
) -> list[dict[str, str | None]]:
    return [
        {
            "stated_support": step.stated_support,
            "quote": step.quote,
            "kind": step.kind.value,
            "source_url": step.source_url,
        }
        for step in steps
    ]


def _steps_from_json(
    steps: Sequence[dict[str, str | None]],
) -> tuple[ProposedStep, ...]:
    return tuple(
        ProposedStep(
            stated_support=step["stated_support"] or "",
            quote=step["quote"],
            # A step stored before D58 has no kind.
            kind=StepKind(step.get("kind") or StepKind.PREPARE),
            source_url=step.get("source_url"),
        )
        for step in steps
    )


def _read_to_json(read: JevRead | None) -> dict[str, object] | None:
    if read is None:
        return None
    return {
        "model": read.model,
        "answers": {
            key: {
                "choice": answer.choice,
                "probability": answer.probability,
                "distribution": dict(answer.distribution),
            }
            for key, answer in read.answers.items()
        },
    }


def _read_from_json(raw: Mapping[str, object] | None) -> JevRead | None:
    if raw is None:
        return None
    answers = cast(Mapping[str, Mapping[str, object]], raw["answers"])
    return JevRead(
        model=str(raw["model"]),
        answers={
            key: JevAnswer(
                choice=str(answer["choice"]),
                probability=float(cast(float, answer["probability"])),
                distribution=dict(
                    cast(Mapping[str, float], answer["distribution"])
                ),
            )
            for key, answer in answers.items()
        },
    )


_UNFINISHED: Final = IngestionBatchORM.run_state.in_(
    (RunState.RUNNING.value, RunState.WAITING.value)
)


class PgIngestionRepo:
    _session: Session

    def __init__(self, session: Session) -> None:
        self._session = session

    # -- registered sources -------------------------------------------------

    def next_registered_source_id(self) -> RegisteredSourceId:
        return RegisteredSourceId(uuid.uuid4())

    def save_registered_source(self, source: RegisteredSource, /) -> None:
        logger.debug("saving registered_source url=%s", source.url)
        fields = {
            "jurisdiction_id": source.jurisdiction_id.value,
            "layer": source.layer.value,
            "region": source.region,
            "pages": source.pages,
            "drop_off": source.drop_off,
            "in_columns": source.in_columns,
        }
        stmt = (
            insert(RegisteredSourceORM)
            .values(id=source.id.value, url=source.url, **fields)
            .on_conflict_do_update(
                index_elements=["id"],
                set_={**fields, "updated_at": func.now()},
            )
        )
        with translate_repo_exceptions("RegisteredSource", source.url):
            _ = self._session.execute(stmt)

    def find_registered_source_by_url(
        self, url: str
    ) -> RegisteredSource | None:
        row = self._session.execute(
            select(RegisteredSourceORM).where(RegisteredSourceORM.url == url)
        ).scalar_one_or_none()
        return None if row is None else self._source_to_domain(row)

    def find_registered_source(
        self, source_id: RegisteredSourceId
    ) -> RegisteredSource | None:
        row = self._session.get(RegisteredSourceORM, source_id.value)
        return None if row is None else self._source_to_domain(row)

    @staticmethod
    def _source_to_domain(row: RegisteredSourceORM) -> RegisteredSource:
        return RegisteredSource(
            id=RegisteredSourceId(row.id),
            url=row.url,
            jurisdiction_id=JurisdictionId(row.jurisdiction_id),
            layer=SourceLayer(row.layer),
            region=row.region,
            pages=row.pages,
            drop_off=row.drop_off,
            in_columns=row.in_columns,
        )

    # -- batches ------------------------------------------------------------

    def next_batch_id(self) -> IngestionBatchId:
        return IngestionBatchId(uuid.uuid4())

    def save_batch(self, batch: IngestionBatch, /) -> None:
        logger.debug(
            "saving ingestion_batch id=%s state=%s run_state=%s rules=%d",
            batch.id,
            batch.state,
            batch.run_state,
            len(batch.rules),
        )
        changing = {
            "state": batch.state.value,
            "run_state": batch.run_state.value,
            "finished_at": batch.finished_at,
        }
        stmt = (
            insert(IngestionBatchORM)
            .values(
                id=batch.id.value,
                origin=batch.origin.value,
                registered_source_id=(
                    batch.registered_source_id.value
                    if batch.registered_source_id is not None
                    else None
                ),
                model_id=batch.model_id,
                prompt_version=batch.prompt_version,
                started_at=batch.started_at,
                **changing,
            )
            .on_conflict_do_update(index_elements=["id"], set_=changing)
        )
        with translate_repo_exceptions("IngestionBatch", str(batch.id)):
            _ = self._session.execute(stmt)
            self._save_rules(batch)
            self._save_aliases(batch)
            self._save_parents(batch)
            self._save_catch_alls(batch)

    def _upsert(
        self,
        model: type[_ProposalORM],
        rows: list[dict[str, object]],
        changing: tuple[str, ...],
    ) -> None:
        if not rows:
            return
        stmt = insert(model).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=["id"],
            set_={column: stmt.excluded[column] for column in changing},
        )
        _ = self._session.execute(stmt)

    def _save_rules(self, batch: IngestionBatch) -> None:
        rows: list[dict[str, object]] = [
            {
                "id": rule.id,
                "batch_id": batch.id.value,
                "position": position,
                "material": rule.material,
                "qualifier": rule.qualifier,
                "source_wording": rule.source_wording,
                "stated_support": rule.stated_support,
                "quote": rule.quote,
                "accepted_status": rule.accepted_status.value,
                "disposition": rule.disposition.value,
                "steps": _steps_to_json(rule.steps),
                "effective_from": rule.effective_from,
                "state": rule.state.value,
                "jev_read": _read_to_json(rule.jev_read),
                "jev_failures": rule.jev_failures,
                "replaces_rule_id": (
                    rule.replaces_rule_id.value
                    if rule.replaces_rule_id is not None
                    else None
                ),
                "material_slug": rule.material_slug,
            }
            # Dropped rules follow the batch's rules, in their own order.
            for position, rule in enumerate((*batch.rules, *batch.dropped))
        ]
        self._upsert(
            RuleProposalORM,
            rows,
            ("quote", "steps", "state", "jev_read", "jev_failures"),
        )

    def _save_aliases(self, batch: IngestionBatch) -> None:
        rows: list[dict[str, object]] = [
            {
                "id": alias.id,
                "batch_id": batch.id.value,
                "position": position,
                "material": alias.material,
                "alias": alias.alias,
                "reason": alias.reason,
                "state": alias.state.value,
                "jev_read": _read_to_json(alias.jev_read),
            }
            for position, alias in enumerate(batch.aliases)
        ]
        self._upsert(AliasProposalORM, rows, ("state", "jev_read"))

    def _save_parents(self, batch: IngestionBatch) -> None:
        rows: list[dict[str, object]] = [
            {
                "id": parent.id,
                "batch_id": batch.id.value,
                "position": position,
                "name": parent.name,
                "children": list(parent.children),
                "state": parent.state.value,
            }
            for position, parent in enumerate(batch.parents)
        ]
        self._upsert(ParentMaterialProposalORM, rows, ("state",))

    def _save_catch_alls(self, batch: IngestionBatch) -> None:
        rows: list[dict[str, object]] = [
            {
                "id": catch_all.id,
                "batch_id": batch.id.value,
                "position": position,
                "stated_support": catch_all.stated_support,
                "quote": catch_all.quote,
                "state": catch_all.state.value,
            }
            for position, catch_all in enumerate(batch.catch_alls)
        ]
        self._upsert(CatchAllProposalORM, rows, ("quote", "state"))

    def find_batch(self, batch_id: IngestionBatchId) -> IngestionBatch | None:
        row = self._session.get(IngestionBatchORM, batch_id.value)
        return None if row is None else self._to_domain(row)

    def find_batch_to_change(
        self, batch_id: IngestionBatchId
    ) -> IngestionBatch | None:
        row = self._session.get(
            IngestionBatchORM,
            batch_id.value,
            with_for_update=True,
            populate_existing=True,
        )
        return None if row is None else self._to_domain(row)

    def find_batches(self) -> list[IngestionBatch]:
        rows = self._session.execute(
            select(IngestionBatchORM).order_by(
                IngestionBatchORM.started_at.desc()
            )
        ).scalars()
        return [self._to_domain(row) for row in rows]

    def find_previous_batch(
        self, batch: IngestionBatch, /
    ) -> IngestionBatch | None:
        if batch.registered_source_id is None:
            return None
        row = self._session.execute(
            select(IngestionBatchORM)
            .where(
                IngestionBatchORM.registered_source_id
                == batch.registered_source_id.value,
                IngestionBatchORM.origin == BatchOrigin.SOURCE.value,
                IngestionBatchORM.run_state == RunState.FINISHED.value,
                IngestionBatchORM.started_at < batch.started_at,
            )
            .order_by(IngestionBatchORM.started_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        return None if row is None else self._to_domain(row)

    def find_pending_batches(
        self, source_id: RegisteredSourceId
    ) -> list[IngestionBatch]:
        rows = self._session.execute(
            select(IngestionBatchORM)
            .where(
                IngestionBatchORM.registered_source_id == source_id.value,
                IngestionBatchORM.state == BatchState.PENDING.value,
            )
            .order_by(IngestionBatchORM.started_at)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalars()
        return [self._to_domain(row) for row in rows]

    def find_sources_with_unfinished_runs(self) -> list[RegisteredSourceId]:
        ids = self._session.execute(
            select(IngestionBatchORM.registered_source_id)
            .where(
                _UNFINISHED,
                IngestionBatchORM.registered_source_id.is_not(None),
            )
            .distinct()
        ).scalars()
        return [RegisteredSourceId(i) for i in ids if i is not None]

    def find_unfinished_batches(
        self, source_id: RegisteredSourceId
    ) -> list[IngestionBatch]:
        rows = self._session.execute(
            select(IngestionBatchORM)
            .where(
                IngestionBatchORM.registered_source_id == source_id.value,
                _UNFINISHED,
            )
            .order_by(IngestionBatchORM.started_at)
        ).scalars()
        return [self._to_domain(row) for row in rows]

    # -- mapping ------------------------------------------------------------

    def _proposals[T: _ProposalORM](
        self, model: type[T], batch_id: uuid.UUID
    ) -> list[T]:
        rows = self._session.execute(
            select(model)
            .where(model.batch_id == batch_id)
            .order_by(model.position)
        ).scalars()
        return list(rows)

    def _to_domain(self, row: IngestionBatchORM) -> IngestionBatch:
        rules = [
            RuleProposal(
                id=r.id,
                material=r.material,
                qualifier=r.qualifier,
                source_wording=r.source_wording,
                stated_support=r.stated_support,
                quote=r.quote,
                accepted_status=AcceptedStatus(r.accepted_status),
                disposition=Disposition(r.disposition),
                steps=_steps_from_json(r.steps),
                effective_from=r.effective_from,
                state=RuleProposalState(r.state),
                jev_read=_read_from_json(r.jev_read),
                jev_failures=r.jev_failures,
                replaces_rule_id=(
                    RuleId(r.replaces_rule_id)
                    if r.replaces_rule_id is not None
                    else None
                ),
                material_slug=r.material_slug,
            )
            for r in self._proposals(RuleProposalORM, row.id)
        ]
        aliases = [
            AliasProposal(
                id=a.id,
                material=a.material,
                alias=a.alias,
                reason=a.reason,
                state=AliasProposalState(a.state),
                jev_read=_read_from_json(a.jev_read),
            )
            for a in self._proposals(AliasProposalORM, row.id)
        ]
        parents = [
            ParentMaterialProposal(
                id=p.id,
                name=p.name,
                children=tuple(p.children),
                state=ProposalState(p.state),
            )
            for p in self._proposals(ParentMaterialProposalORM, row.id)
        ]
        catch_alls = [
            CatchAllProposal(
                id=c.id,
                stated_support=c.stated_support,
                quote=c.quote,
                state=ProposalState(c.state),
            )
            for c in self._proposals(CatchAllProposalORM, row.id)
        ]
        return IngestionBatch(
            id=IngestionBatchId(row.id),
            origin=BatchOrigin(row.origin),
            registered_source_id=(
                RegisteredSourceId(row.registered_source_id)
                if row.registered_source_id is not None
                else None
            ),
            model_id=row.model_id,
            prompt_version=row.prompt_version,
            started_at=row.started_at,
            state=BatchState(row.state),
            run_state=RunState(row.run_state),
            finished_at=row.finished_at,
            rules=tuple(
                r for r in rules if r.state is not RuleProposalState.DROPPED
            ),
            dropped=tuple(
                r for r in rules if r.state is RuleProposalState.DROPPED
            ),
            aliases=tuple(aliases),
            parents=tuple(parents),
            catch_alls=tuple(catch_alls),
        )
