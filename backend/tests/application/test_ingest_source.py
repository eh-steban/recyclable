"""IngestSource: one run on a registered source builds a pending batch.

The fake extraction LLM returns the extraction eval set's expected output
for Denver's accepted-items page, read from the eval set's snapshot of
that page, so these tests pin what the run does with a model's output:
the batch it builds, the source it records, what it refuses to write,
and how it waits on Jev.
"""

import dataclasses
import hashlib
import uuid
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import final

import pytest

from src.application.borrow_step import BorrowStep
from src.application.ingest_source import IngestionRunFailedError, IngestSource
from src.domain.exceptions import (
    EntityNotFoundError,
    SourceDocumentPlaceConflictError,
)
from src.domain.ingestion.extraction_llm import (
    ExtractedRule,
    Extraction,
    ExtractionError,
    StoredMaterial,
)
from src.domain.ingestion.jev import JevAnswer, JevUnavailable
from src.domain.ingestion.proposals import (
    AliasProposalState,
    BatchState,
    IngestionBatch,
    IngestionBatchId,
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
from src.domain.ingestion.run_lock import IngestionRunInProgressError
from src.domain.ingestion.source_fetcher import (
    FetchError,
    SourceReader,
    UnreadableSourceError,
)
from src.domain.ingestion.verification import rule_questions
from src.domain.knowledge_base.material import MaterialCategory
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Disposition,
    Rule,
    RuleId,
)
from tests.regression.extraction_set import load_extraction_set
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_material,
    make_rule,
    make_source_document,
)
from tests.utils.fakes.extraction_llm import (
    DENVER_PAGE,
    FakeExtractionLLM,
    denver_page_extraction,
)
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jev_judge import FakeJevJudge, no, yes
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.run_lock import FakeSourceRunLock
from tests.utils.fakes.source_fetcher import (
    FakeSourceFetcher,
    PlainTextReader,
    RefusingReader,
)
from tests.utils.fakes.source_repo import MemSourceRepo


def _page_text() -> str:
    source = load_extraction_set().source(DENVER_PAGE)
    assert source is not None
    return source.text


_PAGE_TEXT = _page_text()
_TIN_LINE = "Tin and steel cans, like soup, fruit, vegetable, and pet food cans"
_CATCH_ALL = "If an item is not listed, do not put it in the recycling."
_METALS_NOTE = "All items should be empty and free of food residue."
_RUN_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)


@final
class _Run:
    """One Denver registration with in-memory repos around IngestSource."""

    def __init__(self) -> None:
        self.jurisdictions = MemJurisdictionRepo()
        self.sources = MemSourceRepo()
        self.rules = MemRuleRepo()
        self.materials = MemMaterialRepo()
        self.ingestion = MemIngestionRepo()
        self.denver = make_jurisdiction(
            name="City and County of Denver", slug="denver-co-us"
        )
        self.jurisdictions.save(self.denver)
        self.registered = RegisteredSource(
            id=RegisteredSourceId(uuid.uuid4()),
            url=DENVER_PAGE,
            jurisdiction_id=self.denver.id,
            layer=SourceLayer.LOCAL,
            region="Colorado",
        )
        self.ingestion.save_registered_source(self.registered)
        self.lock = FakeSourceRunLock()
        self.now = _RUN_AT
        # What each progress commit saw: the batch's run state and rules.
        self.commits: list[tuple[RunState, int]] = []
        self.events: list[str] = []
        # Every batch as of the last progress commit: what a crash leaves.
        self.committed: dict[uuid.UUID, IngestionBatch] = {}
        self.crash_on_sleep: BaseException | None = None
        self.commit_error: Exception | None = None
        # Whether the run held its source at each progress commit.
        self.held_at_commits: list[bool] = []

    def clock(self) -> datetime:
        """The time, a minute on at each reading; sleeping moves it too."""
        now = self.now
        self.now += timedelta(minutes=1)
        return now

    def sleep(self, seconds: float) -> None:
        if self.crash_on_sleep is not None:
            raise self.crash_on_sleep
        self.events.append("sleep")
        self.now += timedelta(seconds=seconds)

    def commit_progress(self) -> None:
        self.held_at_commits.append(self.registered.id in self.lock.holding)
        active = [
            b
            for b in self.ingestion.batches.values()
            if b.run_state in (RunState.RUNNING, RunState.WAITING)
        ]
        if not active and self.commit_error is not None:
            raise self.commit_error
        self.committed = dict(self.ingestion.batches)
        if not active:
            self.events.append("commit")
            return
        [running] = active
        self.commits.append((running.run_state, len(running.rules)))
        self.events.append(f"commit {running.run_state}")

    def ingest(
        self,
        llm: FakeExtractionLLM,
        fetcher: FakeSourceFetcher | None = None,
        reader: SourceReader | None = None,
        judge: FakeJevJudge | None = None,
    ) -> IngestionBatch:
        use_case = IngestSource(
            ingestion_repo=self.ingestion,
            jurisdiction_repo=self.jurisdictions,
            source_repo=self.sources,
            rule_repo=self.rules,
            material_repo=self.materials,
            fetcher=fetcher or FakeSourceFetcher(_PAGE_TEXT.encode()),
            reader=reader or PlainTextReader(title="Accepted for Recycling"),
            llm=llm,
            judge=judge or FakeJevJudge(),
            run_lock=self.lock,
            sleep=self.sleep,
            commit_progress=self.commit_progress,
            clock=self.clock,
        )
        return use_case.execute(DENVER_PAGE)


def _denver_batch() -> IngestionBatch:
    return _Run().ingest(FakeExtractionLLM(denver_page_extraction()))


def _rule(batch: IngestionBatch, material: str) -> RuleProposal:
    [rule] = [r for r in batch.rules if r.material == material]
    return rule


def _aliases_of(batch: IngestionBatch, material: str) -> dict[str, str]:
    return {a.alias: a.reason for a in batch.aliases if a.material == material}


# -- the batch (AC-16, AC-17, AC-18) -----------------------------------------


def test_a_run_leaves_a_pending_batch_of_the_extracted_rules() -> None:
    run = _Run()
    extraction = denver_page_extraction()

    batch = run.ingest(FakeExtractionLLM(extraction))

    assert batch.state is BatchState.PENDING
    assert batch.run_state is RunState.FINISHED
    assert batch.registered_source_id == run.registered.id
    assert run.ingestion.find_batch(batch.id) == batch
    assert len(batch.rules) == len(extraction.rules)
    assert all(rule.stated_support for rule in batch.rules)


def test_the_batch_records_its_model_and_prompt_version() -> None:
    llm = FakeExtractionLLM(
        denver_page_extraction(),
        model_id="claude-sonnet-5-5",
        prompt_version="extract_rules_v1",
    )

    batch = _Run().ingest(llm)

    assert batch.model_id == "claude-sonnet-5-5"
    assert batch.prompt_version == "extract_rules_v1"
    assert batch.started_at == _RUN_AT
    assert batch.finished_at is not None


def test_a_rule_carries_its_status_disposition_and_steps() -> None:
    rule = _rule(_denver_batch(), "steel can")

    assert rule.accepted_status is AcceptedStatus.ACCEPTED
    assert rule.disposition is Disposition.CURBSIDE_RECYCLE
    assert rule.source_wording == _TIN_LINE
    assert rule.stated_support == f"{_TIN_LINE.lower()}."
    assert len(rule.steps) == 2


def test_a_rule_carries_the_effective_date_its_source_states() -> None:
    dated = ExtractedRule(
        material="glass bottle",
        source_wording="Glass bottles, from 1 July 2027",
        stated_support="Glass bottles are collected from 1 July 2027.",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        effective_from=date(2027, 7, 1),
    )
    extraction = Extraction(
        rules=(dated,), aliases=(), parents=(), catch_all=None
    )

    page = FakeSourceFetcher(b"Glass bottles are collected from 1 July 2027.")

    batch = _Run().ingest(FakeExtractionLLM(extraction), fetcher=page)

    assert _rule(batch, "glass bottle").effective_from == date(2027, 7, 1)


# -- the source it read (AC-19, AC-22) ---------------------------------------


def test_the_run_records_the_source_text_and_when_it_was_read() -> None:
    run = _Run()

    _ = run.ingest(FakeExtractionLLM(denver_page_extraction()))

    document = run.sources.find_by_url(DENVER_PAGE)
    assert document is not None
    assert document.source_text == _PAGE_TEXT
    assert document.source_text_hash == (
        hashlib.sha256(_PAGE_TEXT.encode()).hexdigest()
    )
    assert document.fetched_at == _RUN_AT
    assert document.jurisdiction_id == run.denver.id
    assert document.title == "Accepted for Recycling"


def test_reading_an_address_again_updates_its_one_source_record() -> None:
    run = _Run()
    llm = FakeExtractionLLM(denver_page_extraction())

    _ = run.ingest(llm)
    first = run.sources.find_by_url(DENVER_PAGE)
    second_batch = run.ingest(llm)

    documents = run.sources.find_for_jurisdiction(run.denver.id)
    assert [d.url for d in documents] == [DENVER_PAGE]
    assert first is not None
    assert documents[0].id == first.id
    assert documents[0].fetched_at == second_batch.started_at


def test_a_source_already_stored_keeps_its_id_and_title() -> None:
    run = _Run()
    seeded = make_source_document(
        jurisdiction_id=run.denver.id,
        url=DENVER_PAGE,
        title="Accepted for Recycling - City and County of Denver",
        source_text="An older copy of the page.",
    )
    run.sources.save(seeded)

    _ = run.ingest(FakeExtractionLLM(denver_page_extraction()))

    document = run.sources.find_by_url(DENVER_PAGE)
    assert document is not None
    assert document.id == seeded.id
    assert document.title == seeded.title
    assert document.source_text == _PAGE_TEXT


def test_a_second_run_retires_the_pending_batch() -> None:
    run = _Run()
    llm = FakeExtractionLLM(denver_page_extraction())

    first = run.ingest(llm)
    second = run.ingest(llm)

    stored_first = run.ingestion.find_batch(first.id)
    assert stored_first is not None
    assert stored_first.state is BatchState.RETIRED
    assert run.ingestion.find_pending_batches(run.registered.id) == [second]


def test_a_second_run_keeps_a_step_borrowed_while_the_batch_waited() -> None:
    run = _Run()
    llm = FakeExtractionLLM(denver_page_extraction())
    line = "Do not crush your cans."
    run.sources.save(
        make_source_document(
            jurisdiction_id=run.denver.id,
            url="https://www.denvergov.org/faq",
            source_text=line,
        )
    )
    _ = run.ingest(llm)
    _ = BorrowStep(
        ingestion_repo=run.ingestion, source_repo=run.sources
    ).execute("https://www.denvergov.org/faq", line, ["aluminum can"])

    second = run.ingest(llm)

    assert _rule(second, "aluminum can").steps[-1] == ProposedStep(
        line, line, source_url="https://www.denvergov.org/faq"
    )


def test_a_run_leaves_a_pending_correction_on_its_source() -> None:
    run = _Run()
    llm = FakeExtractionLLM(denver_page_extraction())
    first = run.ingest(llm)
    correction = IngestionBatch.correction(
        id=IngestionBatchId(uuid.uuid4()),
        registered_source_id=run.registered.id,
        rule=_rule(first, "glass bottle"),
        model_id="jev-1.13.0",
        at=datetime(2026, 12, 13, tzinfo=UTC),
    )
    run.ingestion.save_batch(correction)

    _ = run.ingest(llm)

    stored = run.ingestion.find_batch(correction.id)
    assert stored is not None
    assert stored.state is BatchState.PENDING


# -- refusals and failures (AC-20, TR-02, AC-08) -----------------------------


def test_a_refused_fetch_writes_no_run_source_or_proposal() -> None:
    run = _Run()
    llm = FakeExtractionLLM(denver_page_extraction())
    refusing = FakeSourceFetcher(
        refusal=FetchError("resolved to private/internal address '10.0.0.1'")
    )

    with pytest.raises(FetchError, match="private"):
        _ = run.ingest(llm, fetcher=refusing)

    assert run.ingestion.batches == {}
    assert run.sources.find_by_url(DENVER_PAGE) is None
    assert llm.requests == []


def test_an_unregistered_address_is_refused_before_any_fetch() -> None:
    run = _Run()
    fetcher = FakeSourceFetcher(_PAGE_TEXT.encode())
    use_case = IngestSource(
        ingestion_repo=run.ingestion,
        jurisdiction_repo=run.jurisdictions,
        source_repo=run.sources,
        rule_repo=run.rules,
        material_repo=run.materials,
        fetcher=fetcher,
        reader=PlainTextReader(),
        llm=FakeExtractionLLM(denver_page_extraction()),
        judge=FakeJevJudge(),
        run_lock=run.lock,
        sleep=run.sleep,
        commit_progress=run.commit_progress,
        clock=run.clock,
    )

    with pytest.raises(EntityNotFoundError, match="example.com"):
        _ = use_case.execute("https://example.com/not-registered")

    assert fetcher.fetched == []


def test_a_failed_extraction_is_recorded_and_keeps_the_pending_batch() -> None:
    run = _Run()
    pending = run.ingest(FakeExtractionLLM(denver_page_extraction()))
    failing = FakeExtractionLLM(error=ExtractionError("reply was not JSON"))

    with pytest.raises(IngestionRunFailedError, match="reply was not JSON"):
        _ = run.ingest(failing)

    failed = [
        b
        for b in run.ingestion.batches.values()
        if b.run_state is RunState.FAILED
    ]
    assert len(failed) == 1
    assert failed[0].rules == ()
    assert failed[0].finished_at is not None
    stored = run.ingestion.find_batch(pending.id)
    assert stored is not None
    assert stored.state is BatchState.PENDING


def _seed_cited_page(run: _Run, quote: str) -> None:
    """The page stored with an older text that a current rule quotes."""
    seeded = make_source_document(
        jurisdiction_id=run.denver.id,
        url=DENVER_PAGE,
        source_text=f"Old copy. {quote} More old text.",
    )
    run.sources.save(seeded)
    run.rules.save(
        make_rule(
            jurisdiction_id=run.denver.id,
            source_document_id=seeded.id,
            source_quote=quote,
        )
    )


def _assert_nothing_written(
    run: _Run,
    llm: FakeExtractionLLM,
    stored_text: str | None,
    pending: IngestionBatch | None = None,
) -> None:
    document = run.sources.find_by_url(DENVER_PAGE)
    if stored_text is None:
        assert document is None
    else:
        assert document is not None
        assert document.source_text == stored_text
    assert llm.requests == []
    expected = [] if pending is None else [pending]
    assert list(run.ingestion.batches.values()) == expected


def test_an_unreadable_source_writes_no_run_source_or_proposal() -> None:
    run = _Run()
    llm = FakeExtractionLLM(denver_page_extraction())
    refusing = RefusingReader(
        UnreadableSourceError("content type 'application/pdf' is not HTML")
    )

    with pytest.raises(UnreadableSourceError, match="not HTML"):
        _ = run.ingest(llm, reader=refusing)

    _assert_nothing_written(run, llm, stored_text=None)


@pytest.mark.parametrize("body", [b"", b"  \n\t \n"])
def test_a_reading_with_no_text_is_refused_before_any_write(
    body: bytes,
) -> None:
    run = _Run()
    pending = run.ingest(FakeExtractionLLM(denver_page_extraction()))
    llm = FakeExtractionLLM(denver_page_extraction())

    with pytest.raises(UnreadableSourceError, match="no text"):
        _ = run.ingest(llm, fetcher=FakeSourceFetcher(body))

    _assert_nothing_written(run, llm, stored_text=_PAGE_TEXT, pending=pending)


def test_a_source_document_under_another_place_is_refused() -> None:
    run = _Run()
    elsewhere = make_jurisdiction(name="Boulder", slug="boulder-co-us")
    run.jurisdictions.save(elsewhere)
    run.sources.save(
        make_source_document(
            jurisdiction_id=elsewhere.id,
            url=DENVER_PAGE,
            source_text="Boulder's copy.",
        )
    )
    llm = FakeExtractionLLM(denver_page_extraction())

    with pytest.raises(SourceDocumentPlaceConflictError, match=DENVER_PAGE):
        _ = run.ingest(llm)

    _assert_nothing_written(run, llm, stored_text="Boulder's copy.")


def test_a_reading_that_drops_cited_text_keeps_the_old_text_versioned() -> None:
    run = _Run()
    quote = "Plastic bags are not accepted."
    _seed_cited_page(run, quote)
    old_text = f"Old copy. {quote} More old text."

    _ = run.ingest(FakeExtractionLLM(denver_page_extraction()))

    document = run.sources.find_by_url(DENVER_PAGE)
    assert document is not None
    assert document.source_text == _PAGE_TEXT
    [kept] = run.sources.find_text_versions(document.id)
    assert kept.source_text == old_text
    assert quote in kept.source_text


def test_reading_the_same_text_again_keeps_no_version() -> None:
    run = _Run()
    _ = run.ingest(FakeExtractionLLM(denver_page_extraction()))

    _ = run.ingest(FakeExtractionLLM(denver_page_extraction()))

    document = run.sources.find_by_url(DENVER_PAGE)
    assert document is not None
    assert run.sources.find_text_versions(document.id) == []


def test_new_text_that_still_holds_every_current_quote_is_recorded() -> None:
    run = _Run()
    _seed_cited_page(run, "Tin and steel cans,  like soup")

    _ = run.ingest(FakeExtractionLLM(denver_page_extraction()))

    document = run.sources.find_by_url(DENVER_PAGE)
    assert document is not None
    assert document.source_text == _PAGE_TEXT


def test_a_superseded_rule_does_not_hold_the_text() -> None:
    run = _Run()
    seeded = make_source_document(
        jurisdiction_id=run.denver.id, url=DENVER_PAGE
    )
    run.sources.save(seeded)
    run.rules.save(
        make_rule(
            jurisdiction_id=run.denver.id,
            source_document_id=seeded.id,
            source_quote="Plastic bags are not accepted.",
            superseded_by=RuleId(uuid.uuid4()),
        )
    )

    _ = run.ingest(FakeExtractionLLM(denver_page_extraction()))

    document = run.sources.find_by_url(DENVER_PAGE)
    assert document is not None
    assert document.source_text == _PAGE_TEXT


# -- the extraction instructions (AC-21, TR-05) ------------------------------


def test_the_model_is_told_the_place_by_display_name() -> None:
    llm = FakeExtractionLLM(denver_page_extraction())

    _ = _Run().ingest(llm)

    [request] = llm.requests
    assert request.place == "City and County of Denver, Colorado"
    assert request.layer is SourceLayer.LOCAL
    assert request.source_text == _PAGE_TEXT


# -- materials, aliases and parents (AC-25 to AC-33) -------------------------


def test_every_rule_carries_its_proposed_material() -> None:
    batch = _denver_batch()

    assert batch.rules
    assert all(rule.material.strip() for rule in batch.rules)


def test_the_aluminum_beverage_cans_rule_is_on_aluminum_can() -> None:
    batch = _denver_batch()

    [rule] = [
        r for r in batch.rules if r.source_wording == "Aluminum beverage cans"
    ]
    assert rule.material == "aluminum can"


def test_soda_can_is_an_alias_of_aluminum_can_with_its_reason() -> None:
    aliases = _aliases_of(_denver_batch(), "aluminum can")

    assert "soda can" in aliases
    assert aliases["soda can"].strip()


def test_soup_can_is_an_alias_of_the_parent_metal_can_not_steel_can() -> None:
    batch = _denver_batch()

    assert "soup can" in _aliases_of(batch, "metal can")
    assert "soup can" not in _aliases_of(batch, "steel can")


def test_the_tin_and_steel_line_makes_exactly_one_rule_on_steel_can() -> None:
    batch = _denver_batch()

    [rule] = [r for r in batch.rules if r.source_wording == _TIN_LINE]
    assert rule.material == "steel can"


def test_tin_can_is_an_alias_of_steel_can_with_its_reason() -> None:
    aliases = _aliases_of(_denver_batch(), "steel can")

    assert "tin can" in aliases
    assert aliases["tin can"].strip()


def test_metal_can_is_a_proposed_parent_linked_to_both_cans() -> None:
    batch = _denver_batch()

    [parent] = [p for p in batch.parents if p.name == "metal can"]
    assert set(parent.children) == {"aluminum can", "steel can"}


# -- notes and the catch-all line (AC-34 to AC-36) ---------------------------


def test_the_metals_note_is_a_step_of_every_metals_rule() -> None:
    batch = _denver_batch()

    for material in ("aluminum can", "steel can", "aluminum foil"):
        steps = [s.stated_support for s in _rule(batch, material).steps]
        assert _METALS_NOTE in steps, material


def test_the_catch_all_line_is_proposed_once_with_its_support() -> None:
    batch = _denver_batch()

    [catch_all] = batch.catch_alls
    assert catch_all.stated_support == _CATCH_ALL


def test_no_rule_is_made_from_the_catch_all_line() -> None:
    batch = _denver_batch()

    assert all(
        _CATCH_ALL not in (rule.source_wording, rule.stated_support)
        for rule in batch.rules
    )


# -- anchoring and Jev (AC-05, AC-06, AC-38, AC-47) --------------------------


def test_every_rule_is_quoted_from_its_source_with_jevs_read() -> None:
    batch = _denver_batch()

    assert batch.rules
    for rule in batch.rules:
        assert rule.quote is not None, rule.material
        assert rule.quote in _PAGE_TEXT, rule.material
        assert rule.jev_read is not None, rule.material
        asked = set(rule_questions(rule))
        assert set(rule.jev_read.answers) == asked, rule.material
    assert all(alias.jev_read is not None for alias in batch.aliases)
    [catch_all] = batch.catch_alls
    assert catch_all.quote is not None
    assert catch_all.quote in _PAGE_TEXT


def test_the_tin_and_steel_rule_is_quoted_as_the_page_words_it() -> None:
    rule = _rule(_denver_batch(), "steel can")

    assert rule.quote == _TIN_LINE
    assert rule.quote != rule.stated_support


def test_a_rule_close_to_no_passage_is_recorded_as_dropped() -> None:
    invented = ExtractedRule(
        material="lithium battery",
        source_wording="Lithium batteries",
        stated_support="Lithium batteries go in the blue cart on Fridays.",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
    )
    extraction = denver_page_extraction()
    extraction = Extraction(
        rules=(*extraction.rules, invented),
        aliases=extraction.aliases,
        parents=extraction.parents,
        catch_all=extraction.catch_all,
    )
    run = _Run()

    batch = run.ingest(FakeExtractionLLM(extraction))

    assert "lithium battery" not in {r.material for r in batch.rules}
    [dropped] = batch.dropped
    assert dropped.material == "lithium battery"
    assert dropped.state is RuleProposalState.DROPPED
    assert run.ingestion.find_batch(batch.id) == batch


def test_an_alias_jev_rejects_is_in_the_batch_marked_rejected() -> None:
    def no_to_aliases(state: Mapping[str, str], key: str) -> JevAnswer:
        return no(state, key) if "alias" in state else yes(state, key)

    extraction = denver_page_extraction()
    batch = _Run().ingest(
        FakeExtractionLLM(extraction), judge=FakeJevJudge(no_to_aliases)
    )

    # The rest are the page's own names, which wait for the owner (D64).
    guessed = {a.alias for a in extraction.aliases}
    states = {a.alias: a.state for a in batch.aliases}
    assert guessed
    assert {states[alias] for alias in guessed} == {
        AliasProposalState.JEV_REJECTED
    }
    assert all(r.state is RuleProposalState.PENDING for r in batch.rules)


# -- waiting on Jev (AC-43, AC-44, AC-45, TR-08, AC-08) ----------------------


def test_a_run_saves_itself_waiting_before_it_sleeps_then_finishes() -> None:
    run = _Run()

    batch = run.ingest(
        FakeExtractionLLM(denver_page_extraction()),
        judge=FakeJevJudge(outages=2),
    )

    assert run.events[:3] == ["commit waiting", "sleep", "sleep"]
    assert run.events[3] == "commit running"
    assert run.commits[0] == (RunState.WAITING, 0)
    assert batch.run_state is RunState.FINISHED
    assert batch.rules
    assert run.ingestion.find_batch(batch.id) == batch


def test_a_run_interrupted_while_waiting_is_committed_as_failed() -> None:
    run = _Run()
    run.crash_on_sleep = KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        _ = run.ingest(
            FakeExtractionLLM(denver_page_extraction()),
            judge=FakeJevJudge(outages=3),
        )

    [committed] = run.committed.values()
    assert committed.run_state is RunState.FAILED
    assert committed.finished_at is not None
    assert committed.rules == ()


def test_a_failure_that_cannot_be_committed_still_raises_the_crash() -> None:
    run = _Run()
    run.crash_on_sleep = KeyboardInterrupt()
    run.commit_error = RuntimeError("the database went away")

    with pytest.raises(KeyboardInterrupt):
        _ = run.ingest(
            FakeExtractionLLM(denver_page_extraction()),
            judge=FakeJevJudge(outages=3),
        )

    [committed] = run.committed.values()
    assert committed.run_state is RunState.WAITING


def test_a_run_on_a_source_another_run_holds_is_refused_before_any_write() -> (
    None
):
    run = _Run()
    run.lock.elsewhere.add(run.registered.id)
    fetcher = FakeSourceFetcher(_PAGE_TEXT.encode())

    with pytest.raises(IngestionRunInProgressError):
        _ = run.ingest(FakeExtractionLLM(denver_page_extraction()), fetcher)

    assert fetcher.fetched == []
    assert run.ingestion.batches == {}
    assert run.sources.find_by_url(DENVER_PAGE) is None


def test_a_run_holds_its_source_from_its_first_commit_to_its_end() -> None:
    run = _Run()

    _ = run.ingest(
        FakeExtractionLLM(denver_page_extraction()),
        judge=FakeJevJudge(outages=1),
    )

    assert run.held_at_commits
    assert all(run.held_at_commits)
    assert run.lock.held == [run.registered.id]
    assert run.lock.holding == set()


def test_a_failed_run_lets_go_of_its_source() -> None:
    run = _Run()

    with pytest.raises(IngestionRunFailedError):
        _ = run.ingest(
            FakeExtractionLLM(denver_page_extraction()),
            judge=FakeJevJudge(
                outages=1, failure=JevUnavailable("HTTP 401: bad key")
            ),
        )

    assert run.lock.held == [run.registered.id]
    assert run.lock.holding == set()


def test_a_run_that_waited_after_a_pending_batch_retires_only_that_one() -> (
    None
):
    run = _Run()
    first = run.ingest(FakeExtractionLLM(denver_page_extraction()))

    second = run.ingest(
        FakeExtractionLLM(denver_page_extraction()),
        judge=FakeJevJudge(outages=1),
    )

    stored_first = run.ingestion.find_batch(first.id)
    assert stored_first is not None
    assert stored_first.state is BatchState.RETIRED
    assert second.state is BatchState.PENDING
    assert run.ingestion.find_pending_batches(run.registered.id) == [second]


def test_a_run_waiting_24_hours_fails_and_keeps_the_pending_batch() -> None:
    run = _Run()
    pending = run.ingest(FakeExtractionLLM(denver_page_extraction()))
    started = run.now

    with pytest.raises(IngestionRunFailedError, match="unreachable"):
        _ = run.ingest(
            FakeExtractionLLM(denver_page_extraction()),
            judge=FakeJevJudge(outages=1_000_000),
        )

    assert run.now - started >= timedelta(hours=24)
    [failed] = [
        b
        for b in run.ingestion.batches.values()
        if b.run_state is RunState.FAILED
    ]
    assert failed.rules == ()
    assert failed.dropped == ()
    stored = run.ingestion.find_batch(pending.id)
    assert stored is not None
    assert stored.state is BatchState.PENDING
    assert run.rules.find_for_jurisdiction(run.denver.id) == []


def test_a_lasting_jev_failure_fails_the_run_at_once() -> None:
    run = _Run()

    with pytest.raises(IngestionRunFailedError, match="HTTP 401"):
        _ = run.ingest(
            FakeExtractionLLM(denver_page_extraction()),
            judge=FakeJevJudge(
                outages=1, failure=JevUnavailable("HTTP 401: bad key")
            ),
        )

    [failed] = list(run.ingestion.batches.values())
    assert failed.run_state is RunState.FAILED
    assert failed.rules == ()
    assert "sleep" not in run.events


# -- re-ingestion over current rules (AC-65, AC-66, AC-69, TR-11) ------------

_ALUMINUM_LINE = "Aluminum beverage cans"


def _linked_extraction() -> Extraction:
    """Denver's extraction with its aluminum rule linked to the seeded
    `aluminum-cans` material, under the D24 name (D36)."""
    extraction = denver_page_extraction()
    return dataclasses.replace(
        extraction,
        rules=tuple(
            dataclasses.replace(rule, material_slug="aluminum-cans")
            if rule.source_wording == _ALUMINUM_LINE
            else rule
            for rule in extraction.rules
        ),
    )


def _anchored_aluminum_quote() -> str:
    [rule] = [
        r for r in _denver_batch().rules if r.source_wording == _ALUMINUM_LINE
    ]
    assert rule.quote is not None
    return rule.quote


def _current_aluminum_rule(
    run: _Run, *, quote: str, extraction_id: uuid.UUID | None
) -> Rule:
    material = make_material(
        slug="aluminum-cans",
        canonical_name="Aluminum beverage can",
        category=MaterialCategory.METAL,
    )
    run.materials.save(material)
    document = make_source_document(
        jurisdiction_id=run.denver.id, url=DENVER_PAGE, source_text=_PAGE_TEXT
    )
    run.sources.save(document)
    rule = make_rule(
        jurisdiction_id=run.denver.id,
        material_id=material.id,
        source_document_id=document.id,
        source_quote=quote,
        extraction_id=extraction_id,
    )
    run.rules.save(rule)
    return rule


def _aluminum_proposals(batch: IngestionBatch) -> list[RuleProposal]:
    return [r for r in batch.rules if r.source_wording == _ALUMINUM_LINE]


def test_the_model_is_given_the_stored_materials_by_slug_and_name() -> None:
    run = _Run()
    run.materials.save(
        make_material(
            slug="aluminum-cans", canonical_name="Aluminum beverage can"
        )
    )
    llm = FakeExtractionLLM(denver_page_extraction())

    _ = run.ingest(llm)

    [request] = llm.requests
    assert request.materials == (
        StoredMaterial(slug="aluminum-cans", name="Aluminum beverage can"),
    )


def test_a_linked_rule_keeps_its_slug_beside_its_proposed_name() -> None:
    run = _Run()
    _ = _current_aluminum_rule(run, quote="Aluminum cans", extraction_id=None)

    batch = run.ingest(FakeExtractionLLM(_linked_extraction()))

    [proposal] = _aluminum_proposals(batch)
    assert proposal.material == "aluminum can"
    assert proposal.material_slug == "aluminum-cans"


def test_an_approved_rule_whose_quote_is_unchanged_is_left_out() -> None:
    run = _Run()
    _ = _current_aluminum_rule(
        run, quote=_anchored_aluminum_quote(), extraction_id=uuid.uuid4()
    )

    batch = run.ingest(FakeExtractionLLM(_linked_extraction()))

    assert _aluminum_proposals(batch) == []
    assert len(batch.rules) == len(denver_page_extraction().rules) - 1


def test_a_rule_whose_quote_changed_is_proposed_as_its_replacement() -> None:
    run = _Run()
    current = _current_aluminum_rule(
        run, quote="Aluminum cans and foil", extraction_id=uuid.uuid4()
    )

    batch = run.ingest(FakeExtractionLLM(_linked_extraction()))

    [proposal] = _aluminum_proposals(batch)
    assert proposal.replaces_rule_id == current.id
    assert batch.replaced_rule_ids == (current.id,)


def test_a_hand_seeded_rule_is_replaced_even_when_its_quote_is_unchanged() -> (
    None
):
    run = _Run()
    seeded = _current_aluminum_rule(
        run, quote=_anchored_aluminum_quote(), extraction_id=None
    )

    batch = run.ingest(FakeExtractionLLM(_linked_extraction()))

    [proposal] = _aluminum_proposals(batch)
    assert proposal.replaces_rule_id == seeded.id


def test_a_proposed_replacement_leaves_the_old_rule_current() -> None:
    run = _Run()
    seeded = _current_aluminum_rule(
        run, quote="Aluminum cans", extraction_id=None
    )

    _ = run.ingest(FakeExtractionLLM(_linked_extraction()))

    assert run.rules.find_for(run.denver.id, seeded.material_id) == [seeded]


def test_a_rule_on_another_material_replaces_nothing() -> None:
    run = _Run()
    _ = _current_aluminum_rule(run, quote="Aluminum cans", extraction_id=None)

    batch = run.ingest(FakeExtractionLLM(denver_page_extraction()))

    assert batch.replaced_rule_ids == ()


# -- a page set in columns (D69) ----------------------------------------------


@pytest.mark.parametrize("marked", [True, False])
def test_a_page_is_read_in_columns_only_when_marked(marked: bool) -> None:
    run = _Run()
    reader = PlainTextReader()
    run.ingestion.save_registered_source(
        dataclasses.replace(run.registered, in_columns=marked)
    )

    _ = run.ingest(FakeExtractionLLM(denver_page_extraction()), reader=reader)

    assert reader.read_in_columns is marked


# -- a drop-off site's page (D67) --------------------------------------------


def test_what_a_drop_off_site_takes_for_recycling_goes_to_drop_off() -> None:
    run = _Run()
    run.ingestion.save_registered_source(
        dataclasses.replace(run.registered, drop_off=True)
    )

    batch = run.ingest(FakeExtractionLLM(denver_page_extraction()))

    curbside = _denver_batch()
    assert _rule(batch, "steel can").disposition is Disposition.DROPOFF
    assert [r.disposition for r in batch.rules] == [
        Disposition.DROPOFF
        if r.disposition is Disposition.CURBSIDE_RECYCLE
        else r.disposition
        for r in curbside.rules
    ]


def test_marking_a_live_page_drop_off_proposes_its_curbside_rules_again() -> (
    None
):
    run = _Run()
    curbside = _current_aluminum_rule(
        run, quote=_anchored_aluminum_quote(), extraction_id=uuid.uuid4()
    )
    run.ingestion.save_registered_source(
        dataclasses.replace(run.registered, drop_off=True)
    )

    batch = run.ingest(FakeExtractionLLM(_linked_extraction()))

    [proposal] = _aluminum_proposals(batch)
    assert proposal.disposition is Disposition.DROPOFF
    assert proposal.replaces_rule_id == curbside.id


def test_an_approved_drop_off_rule_read_again_is_left_out() -> None:
    run = _Run()
    run.ingestion.save_registered_source(
        dataclasses.replace(run.registered, drop_off=True)
    )
    curbside = _current_aluminum_rule(
        run, quote=_anchored_aluminum_quote(), extraction_id=uuid.uuid4()
    )
    run.rules.save(
        dataclasses.replace(curbside, disposition=Disposition.DROPOFF)
    )

    batch = run.ingest(FakeExtractionLLM(_linked_extraction()))

    assert _ALUMINUM_LINE not in {r.source_wording for r in batch.rules}
