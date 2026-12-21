"""The state list: registered at Colorado, read and approved as its layer.

The fake extraction LLM returns the extraction eval set's expected output
for the state list (Tables 21-23), read from the eval set's snapshot of
those pages. A state source goes only to a state place (TR-20), so its
approved rules are Colorado's and never Denver's (AC-91, INV-PROD-002).
"""

from datetime import UTC, datetime
from typing import final

import pytest

from src.application.ingest_source import IngestSource
from src.application.register_source import (
    RegisterSource,
    RegisterSourceCommand,
)
from src.application.review_batch import ReviewBatch
from src.domain.exceptions import SourceLayerPlaceError
from src.domain.ingestion.proposals import IngestionBatch
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.knowledge_base.jurisdiction import JurisdictionType
from tests.regression.extraction_set import load_extraction_set
from tests.utils.builders.knowledge_base import make_jurisdiction
from tests.utils.fakes.catch_all_repo import MemCatchAllRepo
from tests.utils.fakes.extraction_llm import (
    FakeExtractionLLM,
    source_extraction,
)
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jev_judge import FakeJevJudge
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.run_lock import FakeSourceRunLock
from tests.utils.fakes.source_fetcher import FakeSourceFetcher, PlainTextReader
from tests.utils.fakes.source_repo import MemSourceRepo

STATE_LIST = (
    "https://circularactionalliance.org/wp-content/uploads/2026/11/"
    + "CAA-Colorado-Amended-Program-Plan-FINAL-SUBMITTAL.pdf"
)
_PP_RIGID = "PP rigid packaging"
_AT = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def _state_list_text() -> str:
    source = load_extraction_set().source(STATE_LIST)
    assert source is not None
    return source.text


@final
class _Colorado:
    """Colorado, with Denver beneath it, on in-memory repos."""

    def __init__(self) -> None:
        self.jurisdictions = MemJurisdictionRepo()
        self.sources = MemSourceRepo()
        self.rules = MemRuleRepo()
        self.materials = MemMaterialRepo()
        self.ingestion = MemIngestionRepo()
        self.colorado = make_jurisdiction(
            slug="colorado-us", name="Colorado", type=JurisdictionType.STATE
        )
        self.denver = make_jurisdiction(
            slug="denver-co-us", parent_id=self.colorado.id
        )
        self.jurisdictions.save(self.colorado)
        self.jurisdictions.save(self.denver)
        self.reader = PlainTextReader(title="Colorado Program Plan")

    def register(self, place: str) -> None:
        _ = RegisterSource(
            jurisdiction_repo=self.jurisdictions,
            ingestion_repo=self.ingestion,
            source_repo=self.sources,
        ).execute(
            RegisterSourceCommand(
                url=STATE_LIST,
                place_slug=place,
                layer=SourceLayer.STATE,
                region="United States",
                pages="102-106",
            )
        )

    def ingest(self) -> IngestionBatch:
        return IngestSource(
            ingestion_repo=self.ingestion,
            jurisdiction_repo=self.jurisdictions,
            source_repo=self.sources,
            rule_repo=self.rules,
            material_repo=self.materials,
            fetcher=FakeSourceFetcher(_state_list_text().encode()),
            reader=self.reader,
            llm=FakeExtractionLLM(source_extraction(STATE_LIST)),
            judge=FakeJevJudge(),
            run_lock=FakeSourceRunLock(),
            commit_progress=lambda: None,
            clock=lambda: _AT,
        ).execute(STATE_LIST)

    def approve(self, batch: IngestionBatch) -> IngestionBatch:
        return ReviewBatch(
            ingestion_repo=self.ingestion,
            source_repo=self.sources,
            material_repo=self.materials,
            rule_repo=self.rules,
            catch_all_repo=MemCatchAllRepo(),
        ).approve(batch.id)


def test_a_state_source_registered_to_a_city_is_refused() -> None:
    colorado = _Colorado()

    with pytest.raises(SourceLayerPlaceError, match="denver-co-us"):
        colorado.register("denver-co-us")

    assert colorado.ingestion.find_registered_source_by_url(STATE_LIST) is None


def test_the_run_reads_only_the_registered_pages() -> None:
    colorado = _Colorado()
    colorado.register("colorado-us")

    _ = colorado.ingest()

    assert colorado.reader.pages_read == "102-106"


def test_a_category_is_one_rule_on_the_category_s_material() -> None:
    colorado = _Colorado()
    colorado.register("colorado-us")

    batch = colorado.ingest()

    [rule] = [r for r in batch.rules if r.material == _PP_RIGID]
    assert rule.quote is not None
    assert rule.quote.startswith("Polypropylene (PP) Rigid Packaging")
    assert "deli" in rule.quote
    assert not [r for r in batch.rules if r.material == "deli container"]


def test_the_pp_rigid_packaging_aliases_carry_reasons_and_jev_s_read() -> None:
    colorado = _Colorado()
    colorado.register("colorado-us")

    batch = colorado.ingest()

    aliases = [a for a in batch.aliases if a.material == _PP_RIGID]
    assert [a.alias for a in aliases] == ["deli container"]
    assert all(a.reason and a.jev_read is not None for a in aliases)


def test_approved_state_rules_are_colorado_s_never_denver_s() -> None:
    colorado = _Colorado()
    colorado.register("colorado-us")
    batch = colorado.ingest()

    _ = colorado.approve(batch)

    current = colorado.rules.find_current()
    assert current
    assert {r.jurisdiction_id for r in current} == {colorado.colorado.id}
    assert colorado.rules.find_for_jurisdiction(colorado.denver.id) == []
