"""Export the approved data to a file, and load such a file (D39).

The export holds only current rules that carry an extraction record and
only aliases an approval wrote, so nothing hand-seeded leaves the
database (TR-15, INV-DATA-001). The loader checks the whole file before
writing (TR-17), then only inserts: a row whose id or unique key is
already stored is left as it is, so loading never writes over approved
data and a second load changes nothing (TR-16). It writes back only rows
an approval wrote (TR-10, INV-LLM-003).
"""

import logging
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import ValidationError

from src.application.approved_data_file import (
    ApprovedDataFile,
    alias_row,
    batch_of,
    batch_row,
    catch_all_line_row,
    material_of,
    material_row,
    place_of,
    place_row,
    registered_source_of,
    registered_source_row,
    rule_row,
    source_of,
    source_row,
)
from src.domain.exceptions import DomainError
from src.domain.ingestion.ingestion_repo import IngestionRepo
from src.domain.ingestion.proposals import IngestionBatch, IngestionBatchId
from src.domain.ingestion.registered_source import RegisteredSourceId
from src.domain.knowledge_base.catch_all import CatchAllLine
from src.domain.knowledge_base.catch_all_repo import CatchAllRepo
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionId,
)
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo
from src.domain.knowledge_base.material import (
    Material,
    MaterialAlias,
    MaterialId,
)
from src.domain.knowledge_base.material_repo import MaterialRepo
from src.domain.knowledge_base.rule import Rule, RuleId, StepSource
from src.domain.knowledge_base.rule_repo import RuleRepo
from src.domain.knowledge_base.source import SourceId
from src.domain.knowledge_base.source_repo import SourceRepo

logger = logging.getLogger(__name__)


class ApprovedDataError(DomainError):
    """The file is unreadable, or holds a row it cannot back; nothing of
    it is loaded."""


@dataclass(frozen=True, slots=True)
class ApprovedDataRepos:
    jurisdictions: JurisdictionRepo
    sources: SourceRepo
    ingestion: IngestionRepo
    materials: MaterialRepo
    rules: RuleRepo
    catch_alls: CatchAllRepo


def parse_approved_data(text: str) -> ApprovedDataFile:
    try:
        return ApprovedDataFile.model_validate_json(text)
    except ValidationError as exc:
        raise ApprovedDataError(
            f"not an approved-data file: {exc.error_count()} errors,"
            + f" first: {exc.errors()[0]['msg']}"
        ) from exc


class ExportApprovedData:
    _repos: ApprovedDataRepos

    def __init__(self, repos: ApprovedDataRepos) -> None:
        self._repos = repos

    def execute(self) -> ApprovedDataFile:
        repos = self._repos
        rules = sorted(
            (r for r in repos.rules.find_current() if r.extraction_id),
            key=lambda r: str(r.id),
        )
        aliases = sorted(
            (
                alias
                for material in repos.materials.all_materials()
                for alias in repos.materials.find_aliases_for(material.id)
                if alias.proposal_id is not None
            ),
            key=lambda a: (str(a.material_id), a.alias),
        )
        lines = sorted(repos.catch_alls.find_all(), key=lambda c: str(c.id))
        batches = self._batches(rules, aliases, lines)
        materials = self._materials(rules, aliases)
        sources = [
            self._found(repos.sources.find_by_id(SourceId(i)), "source", i)
            for i in sorted(
                {r.source_document_id.value for r in rules}
                | {
                    s.source_document_id.value
                    for r in rules
                    for s in r.step_sources
                }
                | {c.source_document_id.value for c in lines},
                key=str,
            )
        ]
        registered = [
            self._found(
                repos.ingestion.find_registered_source(source_id),
                "registered source",
                source_id.value,
            )
            for source_id in sorted(
                {
                    b.registered_source_id
                    for b in batches
                    if b.registered_source_id is not None
                },
                key=str,
            )
        ]
        places = self._places(
            [s.jurisdiction_id for s in sources]
            + [s.jurisdiction_id for s in registered]
        )
        kept = frozenset(r.id.value for r in rules)
        logger.info(
            "export_approved: rules=%d aliases=%d catch_alls=%d batches=%d"
            + " materials=%d",
            len(rules),
            len(aliases),
            len(lines),
            len(batches),
            len(materials),
        )
        return ApprovedDataFile(
            places=[place_row(p) for p in places],
            sources=[source_row(s) for s in sources],
            registered_sources=[registered_source_row(s) for s in registered],
            batches=[batch_row(b, kept) for b in batches],
            materials=[material_row(m) for m in materials],
            rules=[rule_row(r) for r in rules],
            aliases=[alias_row(a) for a in aliases],
            catch_all_lines=[catch_all_line_row(c) for c in lines],
        )

    @staticmethod
    def _found[T](found: T | None, kind: str, ident: object) -> T:
        if found is None:
            raise ApprovedDataError(f"the {kind} {ident} is not stored")
        return found

    def _batches(
        self,
        rules: list[Rule],
        aliases: list[MaterialAlias],
        lines: list[CatchAllLine],
    ) -> list[IngestionBatch]:
        holding: dict[uuid.UUID, IngestionBatch] = {}
        for batch in self._repos.ingestion.find_batches():
            for proposal in (*batch.rules, *batch.dropped, *batch.aliases):
                holding[proposal.id] = batch
        wanted = [r.extraction_id for r in rules] + [
            a.proposal_id for a in aliases
        ]
        by_id: dict[uuid.UUID, IngestionBatch] = {}
        for proposal_id in wanted:
            batch = holding.get(proposal_id) if proposal_id else None
            if batch is None:
                raise ApprovedDataError(
                    f"the proposal {proposal_id} is in no stored batch"
                )
            by_id[batch.id.value] = batch
        for line in lines:
            if line.batch_id not in by_id:
                by_id[line.batch_id] = self._found(
                    self._repos.ingestion.find_batch(
                        IngestionBatchId(line.batch_id)
                    ),
                    "batch",
                    line.batch_id,
                )
        return [by_id[i] for i in sorted(by_id, key=str)]

    def _places(self, ids: list[JurisdictionId]) -> list[Jurisdiction]:
        """The places named, with every parent above them."""
        found: dict[JurisdictionId, Jurisdiction] = {}
        while ids:
            place_id = ids.pop()
            if place_id in found:
                continue
            place = self._found(
                self._repos.jurisdictions.find_by_id(place_id),
                "place",
                place_id,
            )
            found[place_id] = place
            if place.parent_id is not None:
                ids.append(place.parent_id)
        return sorted(found.values(), key=lambda p: str(p.id))

    def _materials(
        self, rules: list[Rule], aliases: list[MaterialAlias]
    ) -> list[Material]:
        found: dict[MaterialId, Material] = {}
        ids = [r.material_id for r in rules] + [a.material_id for a in aliases]
        while ids:
            material_id = ids.pop()
            if material_id in found:
                continue
            material = self._found(
                self._repos.materials.find_by_id(material_id),
                "material",
                material_id,
            )
            found[material_id] = material
            if material.parent_id is not None:
                ids.append(material.parent_id)
        return sorted(found.values(), key=lambda m: m.slug)


def _check(data: ApprovedDataFile) -> None:
    """TR-17: refuse the whole file if any row lacks what backs it."""
    places = {p.id for p in data.places}
    sources = {s.id for s in data.sources}
    registered = {s.id for s in data.registered_sources}
    materials = {m.id for m in data.materials}
    proposals = {p.id for b in data.batches for p in (*b.rules, *b.dropped)}
    alias_proposals = {a.id for b in data.batches for a in b.aliases}
    catch_alls = {c.id for b in data.batches for c in b.catch_alls}
    problems: list[str] = []

    def need(ok: bool, problem: str) -> None:
        if not ok:
            problems.append(problem)

    for r in data.rules:
        need(
            r.extraction_id is not None,
            f"rule {r.id} has no extraction record",
        )
        need(
            r.extraction_id is None or r.extraction_id in proposals,
            f"rule {r.id}'s extraction record {r.extraction_id} is not in"
            + " the file",
        )
        need(
            r.source_document_id in sources,
            f"rule {r.id} names source {r.source_document_id}, which is not"
            + " in the file",
        )
        need(
            all(s.source_document_id in sources for s in r.step_sources),
            f"rule {r.id} has a step whose source is not in the file",
        )
        need(r.jurisdiction_id in places, f"rule {r.id} has no place")
        need(r.material_id in materials, f"rule {r.id} has no material")
    for a in data.aliases:
        need(
            a.proposal_id is not None and a.proposal_id in alias_proposals,
            f"alias {a.alias!r} has no approved alias proposal in the file",
        )
        need(a.material_id in materials, f"alias {a.alias!r} has no material")
    for c in data.catch_all_lines:
        need(
            c.id in catch_alls and c.source_document_id in sources,
            f"catch-all line {c.id} lacks its proposal or source",
        )
    for p in data.places:
        need(
            p.parent_id is None or p.parent_id in places,
            f"place {p.slug} has no parent in the file",
        )
    for s in data.sources:
        need(s.jurisdiction_id in places, f"source {s.url} has no place")
    for s in data.registered_sources:
        need(s.jurisdiction_id in places, f"registered {s.url} has no place")
    for b in data.batches:
        need(
            b.registered_source_id is None
            or b.registered_source_id in registered,
            f"batch {b.id} has no registered source in the file",
        )
    for m in data.materials:
        need(
            m.parent_id is None or m.parent_id in materials,
            f"material {m.slug} has no parent in the file",
        )
    if problems:
        raise ApprovedDataError(
            f"the file is refused; nothing is loaded: {'; '.join(problems)}"
        )


class _HasParent(Protocol):
    @property
    def id(self) -> uuid.UUID: ...

    @property
    def parent_id(self) -> uuid.UUID | None: ...


def _parents_first[R: _HasParent](rows: Iterable[R]) -> list[R]:
    pending = list(rows)
    ordered: list[R] = []
    placed: set[uuid.UUID] = set()
    while pending:
        ready = [
            m for m in pending if m.parent_id is None or m.parent_id in placed
        ]
        if not ready:
            raise ApprovedDataError("the file's rows form a parent loop")
        ordered.extend(ready)
        placed.update(m.id for m in ready)
        pending = [m for m in pending if m.id not in placed]
    return ordered


@dataclass
class LoadCounts:
    """Rows the load inserted, by kind; a row already stored is not one."""

    written: dict[str, int] = field(default_factory=dict[str, int])

    def add(self, kind: str) -> None:
        self.written[kind] = self.written.get(kind, 0) + 1


class LoadApprovedData:
    _repos: ApprovedDataRepos

    def __init__(self, repos: ApprovedDataRepos) -> None:
        self._repos = repos

    def execute(self, data: ApprovedDataFile) -> LoadCounts:
        _check(data)
        repos = self._repos
        counts = LoadCounts()

        places: dict[uuid.UUID, JurisdictionId] = {}
        for row in _parents_first(data.places):
            stored = repos.jurisdictions.find_by_id(
                JurisdictionId(row.id)
            ) or repos.jurisdictions.find_by_slug(row.slug)
            parent = (
                places[row.parent_id] if row.parent_id is not None else None
            )
            places[row.id] = self._keep_or_insert(
                stored.id if stored else None,
                lambda row=row, parent=parent: repos.jurisdictions.save(
                    place_of(row, parent)
                ),
                JurisdictionId(row.id),
                "places",
                counts,
            )

        sources: dict[uuid.UUID, SourceId] = {}
        for row in data.sources:
            stored = repos.sources.find_by_id(
                SourceId(row.id)
            ) or repos.sources.find_by_url(row.url)
            sources[row.id] = self._keep_or_insert(
                stored.id if stored else None,
                lambda row=row: repos.sources.save(
                    source_of(row, places[row.jurisdiction_id])
                ),
                SourceId(row.id),
                "sources",
                counts,
            )

        registered: dict[uuid.UUID, RegisteredSourceId] = {}
        for row in data.registered_sources:
            stored = repos.ingestion.find_registered_source(
                RegisteredSourceId(row.id)
            ) or repos.ingestion.find_registered_source_by_url(row.url)
            registered[row.id] = self._keep_or_insert(
                stored.id if stored else None,
                lambda row=row: repos.ingestion.save_registered_source(
                    registered_source_of(row, places[row.jurisdiction_id])
                ),
                RegisteredSourceId(row.id),
                "registered_sources",
                counts,
            )

        for row in data.batches:
            if repos.ingestion.find_batch(IngestionBatchId(row.id)) is None:
                repos.ingestion.save_batch(
                    batch_of(
                        row,
                        registered[row.registered_source_id]
                        if row.registered_source_id is not None
                        else None,
                    )
                )
                counts.add("batches")

        materials: dict[uuid.UUID, MaterialId] = {}
        for row in _parents_first(data.materials):
            stored = repos.materials.find_by_id(
                MaterialId(row.id)
            ) or repos.materials.find_by_slug(row.slug)
            parent = (
                materials[row.parent_id] if row.parent_id is not None else None
            )
            materials[row.id] = self._keep_or_insert(
                stored.id if stored else None,
                lambda row=row, parent=parent: repos.materials.save(
                    material_of(row, parent)
                ),
                MaterialId(row.id),
                "materials",
                counts,
            )

        self._load_rules(data, places, materials, sources, counts)
        for row in data.aliases:
            material_id = materials[row.material_id]
            if row.alias not in {
                a.alias for a in repos.materials.find_aliases_for(material_id)
            }:
                repos.materials.save_alias(
                    MaterialAlias(
                        material_id=material_id,
                        alias=row.alias,
                        weight=row.weight,
                        proposal_id=row.proposal_id,
                        analogy=row.analogy,
                    )
                )
                counts.add("aliases")
        for row in data.catch_all_lines:
            source_id = sources[row.source_document_id]
            if repos.catch_alls.find_for_source(source_id) is None:
                repos.catch_alls.save(
                    CatchAllLine(
                        id=row.id,
                        source_document_id=source_id,
                        quote=row.quote,
                        batch_id=row.batch_id,
                    )
                )
                counts.add("catch_all_lines")
        logger.info("load_approved: inserted=%s", counts.written)
        return counts

    @staticmethod
    def _keep_or_insert[I](
        stored: I | None,
        insert: Callable[[], None],
        own: I,
        kind: str,
        counts: LoadCounts,
    ) -> I:
        if stored is not None:
            return stored
        insert()
        counts.add(kind)
        return own

    def _load_rules(
        self,
        data: ApprovedDataFile,
        places: dict[uuid.UUID, JurisdictionId],
        materials: dict[uuid.UUID, MaterialId],
        sources: dict[uuid.UUID, SourceId],
        counts: LoadCounts,
    ) -> None:
        repos = self._repos
        for row in data.rules:
            if repos.rules.find_by_id(RuleId(row.id)) is not None:
                continue
            place = places[row.jurisdiction_id]
            material = materials[row.material_id]
            if any(
                r.material_id == material
                and r.qualifier == row.qualifier
                and r.effective_from == row.effective_from
                for r in repos.rules.find_for_jurisdiction(place)
            ):
                continue
            repos.rules.save(
                Rule(
                    id=RuleId(row.id),
                    jurisdiction_id=place,
                    material_id=material,
                    disposition=row.disposition,
                    accepted_status=row.accepted_status,
                    source_document_id=sources[row.source_document_id],
                    source_quote=row.source_quote,
                    preparation_steps=tuple(row.preparation_steps),
                    exceptions=tuple(row.exceptions),
                    warnings=tuple(row.warnings),
                    confidence=row.confidence,
                    effective_from=row.effective_from,
                    qualifier=row.qualifier,
                    extraction_id=row.extraction_id,
                    step_sources=tuple(
                        StepSource(s.step, sources[s.source_document_id])
                        for s in row.step_sources
                    ),
                )
            )
            counts.add("rules")
