"""Rule-by-rule changes: one rule approved or rejected alone, a live rule
retired or replaced by the owner's corrected version (D22).
"""

import dataclasses
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from src.application.change_rule import ChangeRule, RuleCorrection
from src.application.review_batch import ReviewBatch
from src.domain.exceptions import (
    ApprovalConflictError,
    EntityNotFoundError,
    RuleNotCurrentError,
)
from src.domain.ingestion.jev import JevUnavailable
from src.domain.ingestion.proposals import (
    BatchOrigin,
    BatchProposals,
    BatchState,
    BatchStateError,
    BatchWrongStateError,
    IngestionBatch,
    IngestionBatchId,
    RuleNotPendingError,
    RuleProposal,
    RuleProposalState,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    RegisteredSourceId,
    SourceLayer,
)
from src.domain.ingestion.verification import (
    RULE_QUESTIONS,
    CorrectionNotAnchoredError,
)
from src.domain.knowledge_base.jurisdiction import Jurisdiction
from src.domain.knowledge_base.material import Material
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Confidence,
    Disposition,
    Rule,
    RuleId,
    StepSource,
)
from src.domain.knowledge_base.source import SourceDocument
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_material,
    make_rule,
    make_source_document,
)
from tests.utils.fakes.catch_all_repo import MemCatchAllRepo
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jev_judge import JEV_TEST_MODEL, FakeJevJudge, no
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.source_repo import MemSourceRepo

_PAGE = "https://www.denvergov.org/accepted"
_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
_TEXT = (
    "Aluminum cans go in the purple cart. Rinse the cans before you"
    + " recycle them. Cartons go in the trash. Glass bottles too."
)


@dataclass
class _Place:
    """Denver, its registered page and its live aluminum rule."""

    ingestion: MemIngestionRepo
    jurisdictions: MemJurisdictionRepo
    sources: MemSourceRepo
    materials: MemMaterialRepo
    rules: MemRuleRepo
    denver: Jurisdiction
    registered: RegisteredSource
    document: SourceDocument
    aluminum: Material
    live: Rule

    def review(self) -> ReviewBatch:
        return ReviewBatch(
            ingestion_repo=self.ingestion,
            source_repo=self.sources,
            material_repo=self.materials,
            rule_repo=self.rules,
            catch_all_repo=MemCatchAllRepo(),
        )

    def change(self, judge: FakeJevJudge | None = None) -> ChangeRule:
        return ChangeRule(
            ingestion_repo=self.ingestion,
            jurisdiction_repo=self.jurisdictions,
            source_repo=self.sources,
            material_repo=self.materials,
            rule_repo=self.rules,
            judge=lambda: judge or FakeJevJudge(),
            clock=lambda: _NOW,
        )

    def store(self, *rules: RuleProposal) -> IngestionBatch:
        batch = IngestionBatch.start_from_source(
            id=IngestionBatchId(uuid.uuid4()),
            registered_source_id=self.registered.id,
            model_id="claude-opus-5-5",
            prompt_version="extract_rules_v2",
            started_at=_AT,
        ).finish(BatchProposals(rules=rules), _AT)
        self.ingestion.save_batch(batch)
        return batch

    def current_named(self, name: str) -> list[Rule]:
        return [
            r
            for r in self.rules.find_for_jurisdiction(self.denver.id)
            if (m := self.materials.find_by_id(r.material_id)) is not None
            and m.canonical_name == name
        ]

    def batch(self, batch_id: IngestionBatchId) -> IngestionBatch:
        found = self.ingestion.find_batch(batch_id)
        assert found is not None
        return found


def _place() -> _Place:
    denver = make_jurisdiction()
    jurisdictions = MemJurisdictionRepo()
    jurisdictions.save(denver)
    registered = RegisteredSource(
        id=RegisteredSourceId(uuid.uuid4()),
        url=_PAGE,
        jurisdiction_id=denver.id,
        layer=SourceLayer.LOCAL,
        region="Colorado",
    )
    ingestion = MemIngestionRepo()
    ingestion.save_registered_source(registered)
    sources = MemSourceRepo()
    document = make_source_document(
        jurisdiction_id=denver.id, url=_PAGE, source_text=_TEXT
    )
    sources.save(document)
    materials = MemMaterialRepo()
    aluminum = make_material(
        slug="aluminum-cans", canonical_name="aluminum can"
    )
    materials.save(aluminum)
    rules = MemRuleRepo()
    live = make_rule(
        jurisdiction_id=denver.id,
        material_id=aluminum.id,
        source_document_id=document.id,
        source_quote="Aluminum cans go in the purple cart",
        disposition=Disposition.LANDFILL,
        extraction_id=uuid.uuid4(),
    )
    rules.save(live)
    return _Place(
        ingestion=ingestion,
        jurisdictions=jurisdictions,
        sources=sources,
        materials=materials,
        rules=rules,
        denver=denver,
        registered=registered,
        document=document,
        aluminum=aluminum,
        live=live,
    )


def _rule(
    material: str, *, state: RuleProposalState = RuleProposalState.PENDING
) -> RuleProposal:
    return RuleProposal(
        material=material,
        source_wording=f"{material.capitalize()}s",
        stated_support=f"{material}s are taken",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        quote=f"{material.capitalize()}s",
        state=state,
    )


def _correction(
    support: str = "Aluminum cans go in the purple cart",
) -> RuleCorrection:
    return RuleCorrection(
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        qualifier=None,
        effective_from=None,
        steps=("Rinse the cans before you recycle them",),
        stated_support=support,
    )


# -- one rule approved or rejected alone (AC-81, AC-82) ----------------------


def test_a_pending_rule_approved_alone_is_current() -> None:
    place = _place()
    carton, glass = _rule("carton"), _rule("glass bottle")
    batch = place.store(carton, glass)

    after = place.review().approve_rule(batch.id, carton.id)

    [rule] = place.current_named("carton")
    assert rule.extraction_id == carton.id
    assert rule.source_document_id == place.document.id
    assert place.current_named("glass bottle") == []
    assert after.state is BatchState.PENDING
    assert [r.state for r in place.batch(batch.id).rules] == [
        RuleProposalState.APPROVED,
        RuleProposalState.PENDING,
    ]


def test_a_failed_rule_approved_alone_is_current_flagged() -> None:
    place = _place()
    carton = _rule("carton", state=RuleProposalState.FAILED)
    batch = place.store(carton)

    _ = place.review().approve_rule(batch.id, carton.id)

    [rule] = place.current_named("carton")
    assert rule.confidence is Confidence.LOW


def test_approving_the_batch_after_one_rule_writes_the_rest() -> None:
    place = _place()
    carton, glass = _rule("carton"), _rule("glass bottle")
    batch = place.store(carton, glass)
    _ = place.review().approve_rule(batch.id, carton.id)

    _ = place.review().approve(batch.id)

    assert len(place.current_named("carton")) == 1
    assert len(place.current_named("glass bottle")) == 1


def test_approving_alone_a_rule_already_approved_is_refused() -> None:
    place = _place()
    carton = _rule("carton")
    batch = place.store(carton, _rule("glass bottle"))
    _ = place.review().approve_rule(batch.id, carton.id)

    with pytest.raises(RuleNotPendingError):
        _ = place.review().approve_rule(batch.id, carton.id)

    assert len(place.current_named("carton")) == 1


def test_approving_alone_a_rejected_rule_is_refused() -> None:
    place = _place()
    carton = _rule("carton")
    batch = place.store(carton, _rule("glass bottle"))
    _ = place.review().reject_rule(batch.id, carton.id)

    with pytest.raises(RuleNotPendingError):
        _ = place.review().approve_rule(batch.id, carton.id)

    assert place.current_named("carton") == []


def test_approving_alone_a_rule_of_an_approved_batch_is_refused() -> None:
    place = _place()
    carton = _rule("carton")
    batch = place.store(carton)
    _ = place.review().approve(batch.id)

    with pytest.raises(BatchWrongStateError):
        _ = place.review().approve_rule(batch.id, carton.id)


def test_approving_alone_a_rule_of_an_unfinished_run_is_refused() -> None:
    place = _place()
    batch = IngestionBatch.start_from_source(
        id=IngestionBatchId(uuid.uuid4()),
        registered_source_id=place.registered.id,
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v2",
        started_at=_AT,
    )
    place.ingestion.save_batch(batch)

    with pytest.raises(BatchStateError):
        _ = place.review().approve_rule(batch.id, uuid.uuid4())


def test_approving_alone_a_rule_not_in_the_batch_is_not_found() -> None:
    place = _place()
    batch = place.store(_rule("carton"))

    with pytest.raises(EntityNotFoundError):
        _ = place.review().approve_rule(batch.id, uuid.uuid4())


def test_approving_alone_a_second_rule_on_a_current_key_is_refused() -> None:
    place = _place()
    aluminum = _rule("aluminum can")
    batch = place.store(aluminum)

    with pytest.raises(ApprovalConflictError):
        _ = place.review().approve_rule(batch.id, aluminum.id)

    assert place.current_named("aluminum can") == [place.live]
    assert place.batch(batch.id).rules[0].state is RuleProposalState.PENDING


def test_a_pending_rule_rejected_alone_is_never_current() -> None:
    place = _place()
    carton, glass = _rule("carton"), _rule("glass bottle")
    batch = place.store(carton, glass)

    _ = place.review().reject_rule(batch.id, carton.id)
    _ = place.review().approve(batch.id)

    assert place.current_named("carton") == []
    assert len(place.current_named("glass bottle")) == 1


def test_rejecting_a_rule_approved_alone_is_refused() -> None:
    place = _place()
    carton = _rule("carton")
    batch = place.store(carton, _rule("glass bottle"))
    _ = place.review().approve_rule(batch.id, carton.id)

    with pytest.raises(RuleNotPendingError):
        _ = place.review().reject_rule(batch.id, carton.id)

    assert len(place.current_named("carton")) == 1


# -- the live rules, and retiring one (AC-83, AC-84) -------------------------


def test_the_live_rules_of_a_place_name_their_material_and_source() -> None:
    place = _place()

    live = place.change().live_rules(place.denver.slug)

    assert live.place == place.denver
    [rule] = live.rules
    assert rule.rule == place.live
    assert rule.material == place.aluminum
    assert rule.source_url == _PAGE


def test_the_live_rules_of_an_unknown_place_are_not_found() -> None:
    with pytest.raises(EntityNotFoundError):
        _ = _place().change().live_rules("nowhere")


def test_a_retired_rule_is_no_longer_current() -> None:
    place = _place()

    live = place.change().retire(place.live.id)

    assert live.rules == []
    assert place.current_named("aluminum can") == []


def test_a_retired_rule_is_kept_marked_retired() -> None:
    place = _place()

    _ = place.change().retire(place.live.id)

    kept = place.rules.find_by_id(place.live.id)
    assert kept is not None
    assert kept.retired_at == _NOW
    assert kept.source_quote == place.live.source_quote


def test_retiring_a_retired_rule_is_refused() -> None:
    place = _place()
    _ = place.change().retire(place.live.id)

    with pytest.raises(RuleNotCurrentError):
        _ = place.change().retire(place.live.id)


def test_retiring_a_missing_rule_is_not_found() -> None:
    place = _place()

    with pytest.raises(EntityNotFoundError):
        _ = place.change().retire(make_rule().id)


# -- a corrected version (AC-85 to AC-89) ------------------------------------


def test_a_correction_quotes_a_passage_of_its_source() -> None:
    place = _place()

    batch = place.change().propose_correction(place.live.id, _correction())

    [proposal] = batch.rules
    assert proposal.quote == "Aluminum cans go in the purple cart."
    assert proposal.quote in place.document.source_text
    assert [s.quote for s in proposal.steps] == [
        "Rinse the cans before you recycle them."
    ]


def test_a_correction_on_one_item_of_a_pair_tells_jev_of_the_other() -> None:
    place = _place()
    line = "Branches & Leaves"
    place.document = dataclasses.replace(
        place.document, source_text=f"Compost these items\n{line}\nWeeds"
    )
    place.sources.save(place.document)
    ids = dict[str, RuleId]()
    for name, quote in (
        ("branch", line),
        ("leaf", line),
        ("weed", "Weeds"),
        ("leaf bag", "Leaves"),
    ):
        material = make_material(slug=name, canonical_name=name)
        place.materials.save(material)
        rule = make_rule(
            jurisdiction_id=place.denver.id,
            material_id=material.id,
            source_document_id=place.document.id,
            source_quote=quote,
            extraction_id=uuid.uuid4(),
        )
        place.rules.save(rule)
        ids[name] = rule.id
    judge = FakeJevJudge()

    batch = place.change(judge).propose_correction(
        ids["branch"], dataclasses.replace(_correction(line), steps=())
    )

    [call] = judge.calls
    assert call.state["quote"] == "Branches, Leaves"
    assert 'the one it calls "Branches"' in call.state["item"]
    assert batch.rules[0].quote == line


def test_a_rule_quoting_part_of_an_items_name_is_not_on_its_line() -> None:
    place = _place()
    metal = make_material(slug="aluminum", canonical_name="aluminum")
    place.materials.save(metal)
    place.rules.save(
        make_rule(
            jurisdiction_id=place.denver.id,
            material_id=metal.id,
            source_document_id=place.document.id,
            source_quote="Aluminum",
            extraction_id=uuid.uuid4(),
        )
    )
    judge = FakeJevJudge()

    _ = place.change(judge).propose_correction(place.live.id, _correction())

    [call] = judge.calls
    assert "item" not in call.state


def test_a_correction_close_to_no_passage_is_refused_and_not_stored() -> None:
    place = _place()

    with pytest.raises(CorrectionNotAnchoredError):
        _ = place.change().propose_correction(
            place.live.id, _correction("Batteries explode in the truck")
        )

    assert place.ingestion.find_batches() == []


def test_a_correction_carries_jevs_read() -> None:
    place = _place()

    batch = place.change().propose_correction(place.live.id, _correction())

    [proposal] = batch.rules
    assert proposal.jev_read is not None
    assert proposal.jev_read.model == JEV_TEST_MODEL
    assert set(proposal.jev_read.answers) == set(RULE_QUESTIONS)
    assert proposal.state is RuleProposalState.PENDING


def test_a_correction_jev_rejects_is_flagged_failed() -> None:
    place = _place()

    batch = place.change(FakeJevJudge(no)).propose_correction(
        place.live.id, _correction()
    )

    [proposal] = batch.rules
    assert proposal.state is RuleProposalState.FAILED
    assert proposal.jev_failures == 1


def test_a_correction_jev_cannot_read_is_not_stored() -> None:
    place = _place()
    judge = FakeJevJudge(down=lambda: True)

    with pytest.raises(JevUnavailable):
        _ = place.change(judge).propose_correction(place.live.id, _correction())

    assert place.ingestion.find_batches() == []


def test_a_correction_is_a_pending_batch_replacing_the_live_rule() -> None:
    place = _place()

    batch = place.change().propose_correction(place.live.id, _correction())

    stored = place.batch(batch.id)
    assert stored.origin is BatchOrigin.CORRECTION
    assert stored.registered_source_id == place.registered.id
    assert stored.state is BatchState.PENDING
    [proposal] = stored.rules
    assert proposal.replaces_rule_id == place.live.id
    assert proposal.material_slug == "aluminum-cans"
    assert proposal.disposition is Disposition.CURBSIDE_RECYCLE


def test_the_old_rule_stays_current_until_the_correction_is_approved() -> None:
    place = _place()

    _ = place.change().propose_correction(place.live.id, _correction())

    assert place.current_named("aluminum can") == [place.live]


def test_an_approved_correction_keeps_the_old_rule_marked_replaced() -> None:
    place = _place()
    batch = place.change().propose_correction(place.live.id, _correction())
    [proposal] = batch.rules

    _ = place.review().approve_rule(batch.id, proposal.id)

    [current] = place.current_named("aluminum can")
    old = place.rules.find_by_id(place.live.id)
    assert old is not None
    assert old.superseded_by == current.id
    assert old.disposition is Disposition.LANDFILL


def test_an_approved_correction_is_current() -> None:
    place = _place()
    batch = place.change().propose_correction(place.live.id, _correction())
    [proposal] = batch.rules

    _ = place.review().approve_rule(batch.id, proposal.id)

    [current] = place.current_named("aluminum can")
    assert current.extraction_id == proposal.id
    assert current.disposition is Disposition.CURBSIDE_RECYCLE
    assert current.material_id == place.aluminum.id


def test_a_correction_of_a_retired_rule_is_refused() -> None:
    place = _place()
    _ = place.change().retire(place.live.id)

    with pytest.raises(RuleNotCurrentError):
        _ = place.change().propose_correction(place.live.id, _correction())


def test_a_correction_of_a_missing_rule_is_not_found() -> None:
    place = _place()

    with pytest.raises(EntityNotFoundError):
        _ = place.change().propose_correction(make_rule().id, _correction())


def test_a_correction_of_a_rule_whose_source_is_unregistered_is_not_found() -> (
    None
):
    place = _place()
    other = make_source_document(
        jurisdiction_id=place.denver.id,
        url="https://example.gov/hand-seeded",
        source_text=_TEXT,
    )
    place.sources.save(other)
    seeded = make_rule(
        jurisdiction_id=place.denver.id,
        material_id=make_material(slug="cartons").id,
        source_document_id=other.id,
    )
    place.rules.save(seeded)

    with pytest.raises(EntityNotFoundError):
        _ = place.change().propose_correction(seeded.id, _correction())


def test_a_correction_keeps_the_page_of_a_borrowed_step() -> None:
    place = _place()
    faq = make_source_document(
        jurisdiction_id=place.denver.id, url="https://www.denvergov.org/faq"
    )
    place.sources.save(faq)
    said = "Do not crush the cans."
    live = dataclasses.replace(
        place.live,
        preparation_steps=(said,),
        step_sources=(StepSource(said, faq.id),),
    )
    place.rules.save(live)
    rinse = "Rinse the cans before you recycle them"

    batch = place.change().propose_correction(
        live.id, dataclasses.replace(_correction(), steps=(said, rinse))
    )

    [proposal] = batch.rules
    assert [(s.quote, s.source_url) for s in proposal.steps] == [
        (said, faq.url),
        (f"{rinse}.", None),
    ]


def test_a_drop_off_sites_correction_is_judged_as_recycling() -> None:
    place = _place()
    place.ingestion.save_registered_source(
        dataclasses.replace(place.registered, drop_off=True)
    )
    judge = FakeJevJudge()

    batch = place.change(judge).propose_correction(
        place.live.id,
        dataclasses.replace(_correction(), disposition=Disposition.DROPOFF),
    )

    [proposal] = batch.rules
    assert proposal.disposition is Disposition.DROPOFF
    [call] = judge.calls
    assert "Goes to: recycling" in call.state["rule"]
