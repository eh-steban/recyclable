"""ReviewBatch: approving a batch, and rejecting or approving its parts.

Approval writes, in one go, each pending or failed rule not rejected
with its source and extraction record, each pending alias, each parent
and its links, and the anchored catch-all; a replacement keeps the rule
it replaces, marked replaced (AC-57 to AC-60, AC-62 to AC-64, AC-67,
AC-68, AC-74 to AC-77, AC-79, AC-80). A batch that would leave two
current rules on one key is refused before any write (TR-09). A linked
hand-seeded material is renamed and keeps its slug (D36, TR-14).
"""

import dataclasses
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime

import pytest

from src.application.review_batch import ReviewBatch
from src.domain.exceptions import ApprovalConflictError, EntityNotFoundError
from src.domain.ingestion.proposals import (
    AliasNotRejectedError,
    AliasProposal,
    AliasProposalState,
    BatchProposals,
    BatchState,
    BatchWrongStateError,
    CatchAllProposal,
    IngestionBatch,
    IngestionBatchId,
    ParentMaterialProposal,
    ProposedStep,
    RuleProposal,
    RuleProposalState,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    RegisteredSourceId,
    SourceLayer,
)
from src.domain.knowledge_base.material import (
    Material,
    MaterialAlias,
    MaterialCategory,
)
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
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
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.source_repo import MemSourceRepo

_PAGE = "https://www.denvergov.org/accepted"
_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_CATCH_ALL = "If an item is not listed, do not put it in the recycling."
_TEXT = "\n".join(
    (
        "Aluminum cans",
        "Cartons",
        "Glass bottles",
        "Glass jars",
        "Paints",
        "Plastic buckets",
        "Steel cans",
        "All items should be empty.",
        _CATCH_ALL,
    )
)


@dataclass
class _Review:
    """Denver with its hand-seeded aluminum rule, and the repos around
    ReviewBatch."""

    ingestion: MemIngestionRepo
    sources: MemSourceRepo
    materials: MemMaterialRepo
    rules: MemRuleRepo
    catch_alls: MemCatchAllRepo
    registered: RegisteredSource
    document: SourceDocument
    aluminum: Material
    seeded_rule: Rule

    def use_case(self) -> ReviewBatch:
        return ReviewBatch(
            ingestion_repo=self.ingestion,
            source_repo=self.sources,
            material_repo=self.materials,
            rule_repo=self.rules,
            catch_all_repo=self.catch_alls,
        )

    def store(self, proposals: BatchProposals) -> IngestionBatch:
        batch = IngestionBatch.start_from_source(
            id=IngestionBatchId(uuid.uuid4()),
            registered_source_id=self.registered.id,
            model_id="claude-opus-5-5",
            prompt_version="extract_rules_v2",
            started_at=_AT,
        ).finish(proposals, _AT)
        self.ingestion.save_batch(batch)
        return batch

    def material_named(self, name: str) -> Material:
        [material] = [
            m
            for m in self.materials.all_materials()
            if m.canonical_name == name
        ]
        return material

    def current(self, material: Material) -> list[Rule]:
        return self.rules.find_for(self.registered.jurisdiction_id, material.id)


def _review() -> _Review:
    denver = make_jurisdiction()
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
        slug="aluminum-cans",
        canonical_name="Aluminum beverage can",
        category=MaterialCategory.METAL,
    )
    materials.save(aluminum)
    rules = MemRuleRepo()
    seeded_rule = make_rule(
        jurisdiction_id=denver.id,
        material_id=aluminum.id,
        source_document_id=document.id,
        source_quote="Aluminum cans",
    )
    rules.save(seeded_rule)
    return _Review(
        ingestion=ingestion,
        sources=sources,
        materials=materials,
        rules=rules,
        catch_alls=MemCatchAllRepo(),
        registered=registered,
        document=document,
        aluminum=aluminum,
        seeded_rule=seeded_rule,
    )


def _rule(
    material: str,
    *,
    state: RuleProposalState = RuleProposalState.PENDING,
    slug: str | None = None,
    replaces: RuleId | None = None,
    effective_from: date | None = None,
    qualifier: str | None = None,
) -> RuleProposal:
    return RuleProposal(
        material=material,
        material_slug=slug,
        qualifier=qualifier,
        source_wording=f"{material.capitalize()}s",
        stated_support=f"{material}s are taken",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        steps=(
            ProposedStep("they are empty", quote="All items should be empty."),
        ),
        quote=f"{material.capitalize()}s",
        state=state,
        replaces_rule_id=replaces,
        effective_from=effective_from,
    )


def _aluminum_replacement(review: _Review) -> RuleProposal:
    return _rule(
        "aluminum can",
        slug="aluminum-cans",
        replaces=review.seeded_rule.id,
    )


# -- rules (AC-57 to AC-60, AC-64, AC-68) ------------------------------------


def test_an_approved_rule_is_current_with_its_source_and_extraction() -> None:
    review = _review()
    proposal = _rule("carton")
    batch = review.store(BatchProposals(rules=(proposal,)))

    _ = review.use_case().approve(batch.id)

    [rule] = review.current(review.material_named("carton"))
    assert rule.extraction_id == proposal.id
    assert rule.source_document_id == review.document.id
    assert rule.source_quote == "Cartons"
    assert rule.preparation_steps == ("All items should be empty.",)


def test_a_replacement_keeps_the_old_rule_marked_replaced() -> None:
    review = _review()
    proposal = _aluminum_replacement(review)
    batch = review.store(BatchProposals(rules=(proposal,)))

    _ = review.use_case().approve(batch.id)

    [current] = review.current(review.aluminum)
    assert current.extraction_id == proposal.id
    old = review.rules.find_by_id(review.seeded_rule.id)
    assert old is not None
    assert old.superseded_by == current.id
    assert old.source_quote == "Aluminum cans"


def test_a_linked_material_is_renamed_and_keeps_its_slug() -> None:
    review = _review()
    batch = review.store(BatchProposals(rules=(_aluminum_replacement(review),)))

    _ = review.use_case().approve(batch.id)

    renamed = review.materials.find_by_id(review.aluminum.id)
    assert renamed is not None
    assert renamed.canonical_name == "aluminum can"
    assert (renamed.form, renamed.made_of) == ("can", "aluminum")
    assert renamed.slug == "aluminum-cans"
    assert len(review.materials.all_materials()) == 1


def test_a_new_material_is_placed_in_the_taxonomy() -> None:
    review = _review()
    batch = review.store(BatchProposals(rules=(_rule("steel can"),)))

    _ = review.use_case().approve(batch.id)

    steel = review.material_named("steel can")
    assert (steel.form, steel.made_of) == ("can", "steel")
    assert steel.category is MaterialCategory.METAL


def test_a_stored_material_approved_again_is_placed_in_the_taxonomy() -> None:
    review = _review()
    stored = make_material(
        slug="steel-can",
        canonical_name="steel can",
        category=MaterialCategory.OTHER,
    )
    review.materials.save(stored)
    batch = review.store(BatchProposals(rules=(_rule("steel can"),)))

    _ = review.use_case().approve(batch.id)

    steel = review.materials.find_by_id(stored.id)
    assert steel is not None
    assert (steel.form, steel.made_of) == ("can", "steel")
    assert steel.category is MaterialCategory.METAL


def test_a_rejected_rule_never_becomes_current() -> None:
    review = _review()
    proposal = _rule("glass jar")
    batch = review.store(BatchProposals(rules=(proposal,)))
    use_case = review.use_case()

    after = use_case.reject_rule(batch.id, proposal.id)

    assert after.state is BatchState.APPROVED

    assert review.rules.find_for_jurisdiction(
        review.registered.jurisdiction_id
    ) == [review.seeded_rule]


def test_a_failed_rule_not_rejected_becomes_current() -> None:
    review = _review()
    batch = review.store(
        BatchProposals(
            rules=(_rule("steel can", state=RuleProposalState.FAILED),)
        )
    )

    _ = review.use_case().approve(batch.id)

    assert len(review.current(review.material_named("steel can"))) == 1


def test_a_dropped_rule_never_becomes_current() -> None:
    review = _review()
    dropped = _rule("invented thing", state=RuleProposalState.DROPPED)
    batch = review.store(BatchProposals(dropped=(dropped,)))

    _ = review.use_case().approve(batch.id)

    assert review.rules.find_for_jurisdiction(
        review.registered.jurisdiction_id
    ) == [review.seeded_rule]
    assert [m.slug for m in review.materials.all_materials()] == [
        "aluminum-cans"
    ]


def test_the_approved_batch_is_saved_approved() -> None:
    review = _review()
    batch = review.store(BatchProposals(rules=(_rule("carton"),)))

    approved = review.use_case().approve(batch.id)

    assert approved.state is BatchState.APPROVED
    assert review.ingestion.find_batch(batch.id) == approved


# -- aliases (AC-62, AC-63, AC-76, AC-77) -------------------------------------


def _aliases_of(review: _Review, material: Material) -> dict[str, object]:
    return {
        a.alias: a.proposal_id
        for a in review.materials.find_aliases_for(material.id)
    }


def test_an_alias_jev_passed_is_current_with_its_proposal() -> None:
    review = _review()
    soda = AliasProposal("aluminum can", "soda can", "a soda can")
    batch = review.store(
        BatchProposals(rules=(_aluminum_replacement(review),), aliases=(soda,))
    )

    _ = review.use_case().approve(batch.id)

    assert _aliases_of(review, review.aluminum) == {"soda can": soda.id}


def test_a_rejected_alias_is_not_current() -> None:
    review = _review()
    soda = AliasProposal("aluminum can", "soda can", "a soda can")
    batch = review.store(
        BatchProposals(rules=(_aluminum_replacement(review),), aliases=(soda,))
    )
    use_case = review.use_case()

    _ = use_case.reject_alias(batch.id, soda.id)
    _ = use_case.approve(batch.id)

    assert _aliases_of(review, review.aluminum) == {}


def test_an_alias_jev_rejected_waits_for_the_owner() -> None:
    review = _review()
    soup = AliasProposal(
        "steel can", "soup can", "a soup can", AliasProposalState.JEV_REJECTED
    )
    batch = review.store(
        BatchProposals(rules=(_rule("steel can"),), aliases=(soup,))
    )

    _ = review.use_case().approve(batch.id)

    assert _aliases_of(review, review.material_named("steel can")) == {}


def test_an_alias_jev_rejected_approved_alone_is_current() -> None:
    review = _review()
    soup = AliasProposal(
        "steel can", "soup can", "a soup can", AliasProposalState.JEV_REJECTED
    )
    batch = review.store(
        BatchProposals(rules=(_rule("steel can"),), aliases=(soup,))
    )
    use_case = review.use_case()
    _ = use_case.approve(batch.id)

    after = use_case.approve_alias(batch.id, soup.id)

    assert _aliases_of(review, review.material_named("steel can")) == {
        "soup can": soup.id
    }
    assert [a.state for a in after.aliases] == [AliasProposalState.APPROVED]


def test_only_an_alias_jev_rejected_is_approved_alone() -> None:
    review = _review()
    soda = AliasProposal("aluminum can", "soda can", "a soda can")
    batch = review.store(BatchProposals(aliases=(soda,)))
    use_case = review.use_case()
    after = use_case.reject_alias(batch.id, soda.id)

    assert after.state is BatchState.APPROVED

    with pytest.raises(AliasNotRejectedError):
        _ = use_case.approve_alias(batch.id, soda.id)

    assert _aliases_of(review, review.aluminum) == {}


def test_an_alias_of_a_batch_not_yet_approved_is_not_approved_alone() -> None:
    review = _review()
    soup = AliasProposal(
        "steel can", "soup can", "a soup can", AliasProposalState.JEV_REJECTED
    )
    batch = review.store(
        BatchProposals(rules=(_rule("steel can"),), aliases=(soup,))
    )

    with pytest.raises(BatchWrongStateError):
        _ = review.use_case().approve_alias(batch.id, soup.id)

    assert review.materials.all_materials() == [review.aluminum]
    assert review.ingestion.find_batch(batch.id) == batch


def _marks_of(review: _Review, material: Material) -> dict[str, bool]:
    return {
        a.alias: a.analogy
        for a in review.materials.find_aliases_for(material.id)
    }


def test_batch_approval_marks_the_named_aliases_as_analogies() -> None:
    review = _review()
    soda = AliasProposal("aluminum can", "soda can", "a soda can")
    crushed = AliasProposal("aluminum can", "crushed can", "a crushed can")
    batch = review.store(
        BatchProposals(
            rules=(_aluminum_replacement(review),), aliases=(soda, crushed)
        )
    )

    _ = review.use_case().approve(batch.id, analogies=(crushed.id,))

    assert _marks_of(review, review.aluminum) == {
        "soda can": False,
        "crushed can": True,
    }


def test_unknown_analogy_id_writes_nothing() -> None:
    review = _review()
    soda = AliasProposal("aluminum can", "soda can", "a soda can")
    batch = review.store(
        BatchProposals(rules=(_aluminum_replacement(review),), aliases=(soda,))
    )
    unknown = uuid.uuid4()

    with pytest.raises(EntityNotFoundError, match=str(unknown)):
        _ = review.use_case().approve(batch.id, analogies=(unknown,))

    assert _aliases_of(review, review.aluminum) == {}
    assert review.current(review.aluminum) == [review.seeded_rule]
    assert review.ingestion.find_batch(batch.id) == batch


def test_a_jev_rejected_alias_named_as_analogy_writes_nothing() -> None:
    review = _review()
    soup = AliasProposal(
        "steel can", "soup can", "a soup can", AliasProposalState.JEV_REJECTED
    )
    batch = review.store(
        BatchProposals(rules=(_rule("steel can"),), aliases=(soup,))
    )

    with pytest.raises(EntityNotFoundError, match=str(soup.id)):
        _ = review.use_case().approve(batch.id, analogies=(soup.id,))

    assert review.materials.all_materials() == [review.aluminum]


def test_alias_approved_alone_as_analogy_is_marked() -> None:
    review = _review()
    soup = AliasProposal(
        "steel can", "soup can", "a soup can", AliasProposalState.JEV_REJECTED
    )
    batch = review.store(
        BatchProposals(rules=(_rule("steel can"),), aliases=(soup,))
    )
    use_case = review.use_case()
    _ = use_case.approve(batch.id)

    _ = use_case.approve_alias(batch.id, soup.id, analogy=True)

    assert _marks_of(review, review.material_named("steel can")) == {
        "soup can": True
    }


def test_an_alias_already_stored_takes_the_mark_this_approval_sets() -> None:
    review = _review()
    review.materials.save_alias(
        MaterialAlias(review.aluminum.id, "crushed can", analogy=True)
    )
    crushed = AliasProposal("aluminum can", "crushed can", "a crushed can")
    batch = review.store(
        BatchProposals(
            rules=(_aluminum_replacement(review),), aliases=(crushed,)
        )
    )

    _ = review.use_case().approve(batch.id)

    assert _marks_of(review, review.aluminum) == {"crushed can": False}


# -- parents and the catch-all (AC-74, AC-75, AC-79, AC-80) -------------------


def test_a_parent_is_current_and_linked_to_its_children() -> None:
    review = _review()
    batch = review.store(
        BatchProposals(
            rules=(_aluminum_replacement(review), _rule("steel can")),
            parents=(
                ParentMaterialProposal(
                    "metal can", ("aluminum can", "steel can")
                ),
            ),
        )
    )

    _ = review.use_case().approve(batch.id)

    parent = review.material_named("metal can")
    aluminum = review.materials.find_by_slug("aluminum-cans")
    steel = review.material_named("steel can")
    assert aluminum is not None
    assert aluminum.parent_id == parent.id
    assert aluminum.canonical_name == "aluminum can"
    assert steel.parent_id == parent.id


def test_the_catch_all_is_current_for_its_source_once_approved() -> None:
    review = _review()
    catch_all = CatchAllProposal("unlisted items are trash", quote=_CATCH_ALL)
    batch = review.store(BatchProposals(catch_alls=(catch_all,)))

    assert review.catch_alls.find_for_source(review.document.id) is None
    _ = review.use_case().approve(batch.id)

    line = review.catch_alls.find_for_source(review.document.id)
    assert line is not None
    assert line.quote == _CATCH_ALL
    assert line.id == catch_all.id
    assert line.batch_id == batch.id.value


def test_a_catch_all_no_passage_anchors_is_never_written() -> None:
    review = _review()
    batch = review.store(
        BatchProposals(catch_alls=(CatchAllProposal("nothing says so"),))
    )

    _ = review.use_case().approve(batch.id)

    assert review.catch_alls.find_all() == []


# -- refusals (TR-09, AC-70) --------------------------------------------------


def _assert_nothing_written(review: _Review, batch: IngestionBatch) -> None:
    assert review.rules.find_for_jurisdiction(
        review.registered.jurisdiction_id
    ) == [review.seeded_rule]
    assert review.materials.all_materials() == [review.aluminum]
    assert review.materials.find_aliases_for(review.aluminum.id) == []
    assert review.catch_alls.find_all() == []
    assert review.ingestion.find_batch(batch.id) == batch


def test_two_rules_on_one_material_and_date_are_refused_before_any_write() -> (
    None
):
    review = _review()
    batch = review.store(
        BatchProposals(
            rules=(
                _rule("paint", effective_from=date(2027, 1, 1)),
                _rule("Paint", effective_from=date(2027, 1, 1)),
            ),
            aliases=(AliasProposal("aluminum can", "soda can", "a soda can"),),
            catch_alls=(CatchAllProposal("unlisted", quote=_CATCH_ALL),),
        )
    )

    with pytest.raises(ApprovalConflictError, match="(?i)paint"):
        _ = review.use_case().approve(batch.id)

    _assert_nothing_written(review, batch)


def test_a_rule_on_a_current_key_that_it_does_not_replace_is_refused() -> None:
    review = _review()
    batch = review.store(
        BatchProposals(rules=(_rule("aluminum can", slug="aluminum-cans"),))
    )

    with pytest.raises(ApprovalConflictError, match="aluminum can"):
        _ = review.use_case().approve(batch.id)

    _assert_nothing_written(review, batch)


def test_replacing_a_rule_no_longer_current_is_refused() -> None:
    review = _review()
    replaced = make_rule(
        jurisdiction_id=review.registered.jurisdiction_id,
        material_id=review.aluminum.id,
        source_document_id=review.document.id,
        superseded_by=review.seeded_rule.id,
    )
    review.rules.save(replaced)
    batch = review.store(
        BatchProposals(rules=(_rule("carton", replaces=replaced.id),))
    )

    with pytest.raises(ApprovalConflictError, match="no longer current"):
        _ = review.use_case().approve(batch.id)


def test_rules_on_one_material_with_other_dates_are_approved() -> None:
    review = _review()
    batch = review.store(
        BatchProposals(
            rules=(
                _rule("paint", effective_from=date(2027, 1, 1)),
                _rule("paint", effective_from=date(2028, 1, 1)),
            )
        )
    )

    _ = review.use_case().approve(batch.id)

    paint = review.material_named("paint")
    assert (
        len(
            [
                r
                for r in review.rules.find_for_jurisdiction(
                    review.registered.jurisdiction_id
                )
                if r.material_id == paint.id
            ]
        )
        == 2
    )


# -- D43: a qualifier is part of a rule's key ---------------------------------


def _current_on(review: _Review, material: Material) -> list[Rule]:
    return [
        r
        for r in review.rules.find_for_jurisdiction(
            review.registered.jurisdiction_id
        )
        if r.material_id == material.id
    ]


def test_two_lines_on_one_material_told_apart_by_qualifier_are_approved() -> (
    None
):
    review = _review()
    small = _rule("plastic bucket", qualifier="up to 5 gallons")
    large = _rule("plastic bucket", qualifier="over 5 gallons")
    batch = review.store(BatchProposals(rules=(small, large)))

    _ = review.use_case().approve(batch.id)

    current = _current_on(review, review.material_named("plastic bucket"))
    assert {(r.qualifier, r.extraction_id) for r in current} == {
        ("up to 5 gallons", small.id),
        ("over 5 gallons", large.id),
    }


def test_two_lines_on_one_material_with_one_qualifier_are_refused() -> None:
    review = _review()
    batch = review.store(
        BatchProposals(
            rules=(
                _rule("plastic bucket", qualifier="over 5 gallons"),
                _rule("plastic bucket", qualifier="over 5 gallons"),
            )
        )
    )

    with pytest.raises(ApprovalConflictError, match="plastic bucket"):
        _ = review.use_case().approve(batch.id)

    _assert_nothing_written(review, batch)


def test_a_rule_on_a_current_qualified_key_it_does_not_replace_is_refused() -> (
    None
):
    review = _review()
    lids = make_rule(
        jurisdiction_id=review.registered.jurisdiction_id,
        material_id=review.aluminum.id,
        source_document_id=review.document.id,
        source_quote="Aluminum lids",
        qualifier="lids",
    )
    review.rules.save(lids)
    batch = review.store(
        BatchProposals(
            rules=(
                _rule("aluminum can", slug="aluminum-cans", qualifier="lids"),
            )
        )
    )

    with pytest.raises(ApprovalConflictError, match="aluminum can"):
        _ = review.use_case().approve(batch.id)


def test_a_qualified_rule_beside_the_unqualified_current_rule_is_approved() -> (
    None
):
    review = _review()
    proposal = _rule("aluminum can", slug="aluminum-cans", qualifier="lids")
    batch = review.store(BatchProposals(rules=(proposal,)))

    _ = review.use_case().approve(batch.id)

    assert {
        (r.qualifier, r.extraction_id)
        for r in _current_on(review, review.aluminum)
    } == {
        (None, None),
        ("lids", proposal.id),
    }


def test_an_approved_batch_is_not_approved_again() -> None:
    review = _review()
    batch = review.store(BatchProposals(rules=(_rule("carton"),)))
    use_case = review.use_case()
    _ = use_case.approve(batch.id)

    with pytest.raises(BatchWrongStateError):
        _ = use_case.approve(batch.id)


def test_an_unknown_batch_is_not_found() -> None:
    with pytest.raises(EntityNotFoundError):
        _ = _review().use_case().approve(IngestionBatchId(uuid.uuid4()))


def test_a_borrowed_step_keeps_its_page_on_the_approved_rule() -> None:
    review = _review()
    said = "Please ensure all containers are empty."
    faq = make_source_document(
        jurisdiction_id=review.document.jurisdiction_id,
        url="https://www.denvergov.org/faq",
        source_text=f"Hello. {said}",
    )
    review.sources.save(faq)
    glass = dataclasses.replace(
        _rule("glass jar"),
        steps=(
            ProposedStep("Empty", "All items should be empty."),
            ProposedStep(said, said, source_url=faq.url),
        ),
    )

    _ = review.use_case().approve(review.store(BatchProposals((glass,))).id)

    [live] = review.current(review.material_named("glass jar"))
    assert live.preparation_steps == ("All items should be empty.", said)
    assert live.step_sources == (StepSource(said, faq.id),)


def test_a_borrowed_step_from_another_places_page_is_not_approved() -> None:
    review = _review()
    review.sources.save(
        make_source_document(url="https://bouldercolorado.gov/faq")
    )
    glass = dataclasses.replace(
        _rule("glass jar"),
        steps=(
            ProposedStep(
                "Rinse", "Rinse.", source_url="https://bouldercolorado.gov/faq"
            ),
        ),
    )
    batch = review.store(BatchProposals((glass,)))

    with pytest.raises(EntityNotFoundError):
        _ = review.use_case().approve(batch.id)


def test_a_step_its_page_no_longer_says_refuses_the_approval() -> None:
    review = _review()
    faq = make_source_document(
        jurisdiction_id=review.document.jurisdiction_id,
        url="https://www.denvergov.org/faq",
        source_text="Rinse all containers.",
    )
    review.sources.save(faq)
    step = ProposedStep("Empty it.", "Empty it.", source_url=faq.url)
    glass = dataclasses.replace(_rule("glass jar"), steps=(step,))
    batch = review.store(BatchProposals((glass,)))

    with pytest.raises(ApprovalConflictError, match="no longer says"):
        _ = review.use_case().approve(batch.id)


@pytest.mark.parametrize(
    "proposals",
    [
        BatchProposals((_rule("steel can"),)),
        BatchProposals(
            (
                dataclasses.replace(
                    _rule("carton"),
                    steps=(ProposedStep("Rinse", quote="Rinse it."),),
                ),
            )
        ),
        BatchProposals(
            catch_alls=(CatchAllProposal("unlisted", quote=_CATCH_ALL),)
        ),
    ],
    ids=["rule", "step", "catch-all"],
)
def test_a_page_read_again_that_no_longer_says_it_refuses_the_approval(
    proposals: BatchProposals,
) -> None:
    review = _review()
    batch = review.store(proposals)
    review.sources.save(
        dataclasses.replace(review.document, source_text="Cartons")
    )

    with pytest.raises(ApprovalConflictError, match="no longer says"):
        _ = review.use_case().approve(batch.id)

    _assert_nothing_written(review, batch)


def test_a_rule_the_page_no_longer_says_is_not_approved_alone() -> None:
    review = _review()
    steel = _rule("steel can")
    batch = review.store(BatchProposals((steel, _rule("carton"))))
    review.sources.save(
        dataclasses.replace(review.document, source_text="Cartons")
    )

    with pytest.raises(ApprovalConflictError, match="no longer says"):
        _ = review.use_case().approve_rule(batch.id, steel.id)

    _assert_nothing_written(review, batch)
