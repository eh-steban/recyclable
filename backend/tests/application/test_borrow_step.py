"""BorrowStep: one page's step added to the pending rules of its place's
other pages, with that page as its source and no model call (D66)."""

import dataclasses
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from src.application.borrow_step import BorrowStep
from src.domain.exceptions import EntityNotFoundError
from src.domain.ingestion.proposals import (
    BatchProposals,
    IngestionBatch,
    IngestionBatchId,
    ProposedStep,
    RuleProposal,
    RuleProposalState,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    RegisteredSourceId,
    SourceLayer,
)
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition
from tests.utils.builders.knowledge_base import make_source_document
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.source_repo import MemSourceRepo

_AT = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
_FAQ = "https://www.denvergov.org/faq"
_LIST = "https://www.denvergov.org/accepted"
_EMPTY = "Please ensure all containers are empty."
_STEP = ProposedStep(_EMPTY, _EMPTY, source_url=_FAQ)


def _rule(
    material: str,
    *,
    qualifier: str | None = None,
    status: AcceptedStatus = AcceptedStatus.ACCEPTED,
    state: RuleProposalState = RuleProposalState.PENDING,
    steps: tuple[ProposedStep, ...] = (),
    disposition: Disposition = Disposition.CURBSIDE_RECYCLE,
) -> RuleProposal:
    return RuleProposal(
        material=material,
        qualifier=qualifier,
        source_wording=material,
        stated_support=material,
        accepted_status=status,
        disposition=disposition,
        quote=material,
        state=state,
        steps=steps,
    )


@dataclass
class _Pages:
    place: JurisdictionId = field(
        default_factory=lambda: JurisdictionId(uuid.uuid4())
    )
    ingestion: MemIngestionRepo = field(default_factory=MemIngestionRepo)
    sources: MemSourceRepo = field(default_factory=MemSourceRepo)

    def page(
        self,
        url: str,
        *rules: RuleProposal,
        text: str = "A page.",
        place: JurisdictionId | None = None,
    ) -> IngestionBatchId:
        """A stored page of the place, with one batch waiting for review."""
        self.sources.save(
            make_source_document(
                jurisdiction_id=place or self.place, url=url, source_text=text
            )
        )
        registered = RegisteredSource(
            id=RegisteredSourceId(uuid.uuid4()),
            url=url,
            jurisdiction_id=place or self.place,
            layer=SourceLayer.LOCAL,
            region="Colorado",
        )
        self.ingestion.save_registered_source(registered)
        batch = IngestionBatch.start_from_source(
            id=IngestionBatchId(uuid.uuid4()),
            registered_source_id=registered.id,
            model_id="claude-opus-5-5",
            prompt_version="extract_rules_v2",
            started_at=_AT,
        ).finish(BatchProposals(rules=rules), _AT)
        self.ingestion.save_batch(batch)
        return batch.id

    def borrow(
        self, quote: str = _EMPTY, unless: str | None = None
    ) -> list[str]:
        changed = BorrowStep(
            ingestion_repo=self.ingestion, source_repo=self.sources
        ).execute(_FAQ, quote, ["container"], unless)
        return [rule.material for batch in changed for rule in batch.rules]

    def steps(self, batch_id: IngestionBatchId) -> list[list[ProposedStep]]:
        batch = self.ingestion.find_batch(batch_id)
        assert batch is not None
        return [list(rule.steps) for rule in batch.rules]


def test_a_step_reaches_the_other_pages_rules_it_covers() -> None:
    pages = _Pages()
    faq = pages.page(_FAQ, _rule("glass bottle"), text=f"Hello. {_EMPTY}")
    listed = pages.page(_LIST, _rule("glass jar"), _rule("newspaper"))

    assert pages.borrow() == ["glass jar"]

    assert pages.steps(listed) == [[_STEP], []]
    assert pages.steps(faq) == [[]]


def test_borrowing_twice_adds_the_step_once() -> None:
    pages = _Pages()
    _ = pages.page(_FAQ, text=_EMPTY)
    listed = pages.page(_LIST, _rule("glass jar"))

    assert pages.borrow() == ["glass jar"]
    assert pages.borrow() == []
    assert pages.steps(listed) == [[_STEP]]


@pytest.mark.parametrize(
    "rule",
    [
        _rule("glass jar", status=AcceptedStatus.REJECTED),
        _rule("glass jar", qualifier="attached to a bottle"),
        _rule("glass jar", state=RuleProposalState.REJECTED),
        _rule("glass jar", state=RuleProposalState.DROPPED),
        _rule("glass jar", steps=(ProposedStep("Empty it", "Empty it."),)),
        _rule("paint can", disposition=Disposition.DROPOFF),
    ],
    ids=["not accepted", "attached", "rejected", "dropped", "says it"]
    + ["not for the cart"],
)
def test_a_rule_the_step_is_not_for_is_left_alone(rule: RuleProposal) -> None:
    pages = _Pages()
    _ = pages.page(_FAQ, text=_EMPTY)
    listed = pages.page(_LIST, rule)

    assert pages.borrow(unless="empty") == []
    assert pages.steps(listed) == [list(rule.steps)]


def test_another_places_rules_do_not_take_the_step() -> None:
    pages = _Pages()
    _ = pages.page(_FAQ, text=_EMPTY)
    boulder = pages.page(
        "https://bouldercolorado.gov/list",
        _rule("glass jar"),
        place=JurisdictionId(uuid.uuid4()),
    )

    assert pages.borrow() == []
    assert pages.steps(boulder) == [[]]


def test_an_approved_batch_is_not_changed() -> None:
    pages = _Pages()
    _ = pages.page(_FAQ, text=_EMPTY)
    listed = pages.page(_LIST, _rule("glass jar"))
    batch = pages.ingestion.find_batch(listed)
    assert batch is not None
    pages.ingestion.save_batch(batch.approve())

    assert pages.borrow() == []


@pytest.mark.parametrize("quote", ["Rinse all containers.", " "])
def test_words_the_page_does_not_say_are_refused(quote: str) -> None:
    pages = _Pages()
    _ = pages.page(_FAQ, text=_EMPTY)
    listed = pages.page(_LIST, _rule("glass jar"))

    with pytest.raises(ValueError, match="does not say"):
        _ = pages.borrow(quote)

    assert pages.steps(listed) == [[]]


def test_a_page_not_stored_is_refused() -> None:
    with pytest.raises(EntityNotFoundError):
        _ = _Pages().borrow()


def test_the_step_is_the_one_line_not_an_edit_of_the_rule() -> None:
    pages = _Pages()
    _ = pages.page(_FAQ, text=_EMPTY)
    before = _rule("glass jar", steps=(ProposedStep("Rinse", "Rinse."),))
    listed = pages.page(_LIST, before)

    _ = pages.borrow()

    batch = pages.ingestion.find_batch(listed)
    assert batch is not None
    assert batch.rules == (
        dataclasses.replace(before, steps=(*before.steps, _STEP)),
    )


def test_the_same_line_with_other_quote_marks_is_not_added_again() -> None:
    pages = _Pages()
    line = "Don't bag containers."
    _ = pages.page(_FAQ, text=line)
    own = ProposedStep(
        "No bags", "Don\N{RIGHT SINGLE QUOTATION MARK}t bag  containers."
    )
    listed = pages.page(_LIST, _rule("glass jar", steps=(own,)))

    assert pages.borrow(line) == []
    assert pages.steps(listed) == [[own]]
