"""The verification loop: anchoring, Jev's reads, retries and outages."""

import dataclasses
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

import pytest

from src.domain.ingestion.anchoring import SourcePassages
from src.domain.ingestion.extraction_llm import (
    ExtractedAlias,
    ExtractedNote,
    ExtractedParent,
    ExtractedRule,
    Extraction,
    ExtractionError,
    StepKind,
)
from src.domain.ingestion.jev import JEV_THRESHOLD, JevAnswer, JevUnavailable
from src.domain.ingestion.proposals import (
    AliasProposal,
    AliasProposalState,
    BatchProposals,
    ProposedStep,
    RuleProposal,
    RuleProposalState,
)
from src.domain.ingestion.verification import (
    ALIAS_QUESTIONS,
    MAX_JEV_FAILURES,
    RULE_QUESTIONS,
    JevOutageError,
    VerificationLoop,
    anchor_rule,
    line_aliases,
    rule_questions,
    rule_state,
)
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition
from tests.utils.fakes.jev_judge import JEV_TEST_MODEL, FakeJevJudge, no, yes

_GLASS = "Glass. Accepted: Beverage bottles; Glass jars."
_METALS = (
    "Metals. Accepted: Aluminum beverage cans; Tin and steel cans, like"
    + " soup, fruit, vegetable, and pet food cans; Aluminum foil (clean and"
    + " balled up). All items should be empty and free of food residue."
)
_PAPER = "Paper. Accepted: greeting cards, postcards, letters."
_PAGE = "\n".join(
    [
        "NO PLASTIC BAGS of any kind allowed in the recycling.",
        _GLASS,
        _METALS,
        _PAPER,
        "If an item is not listed, do not put it in the recycling.",
    ]
)
_TIN_LINE = "Tin and steel cans, like soup, fruit, vegetable, and pet food cans"
_NOTE = "All items should be empty and free of food residue."


_TIN_SUPPORT = (
    "tin and steel cans like soup, fruit, vegetable and pet food cans"
)


def _steel_can(support: str = _TIN_SUPPORT) -> ExtractedRule:
    return ExtractedRule(
        material="steel can",
        source_wording=_TIN_LINE,
        stated_support=support,
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        steps=("all items should be empty and free of food residue",),
    )


def _invented() -> ExtractedRule:
    return ExtractedRule(
        material="lithium battery",
        source_wording="Lithium batteries",
        stated_support="Lithium batteries go in the blue cart.",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
    )


def _extraction(
    *rules: ExtractedRule,
    aliases: tuple[ExtractedAlias, ...] = (),
    catch_all: str | None = None,
    notes: tuple[ExtractedNote, ...] = (),
) -> Extraction:
    return Extraction(
        rules=rules,
        aliases=aliases,
        parents=(ExtractedParent("metal can", ("aluminum can", "steel can")),),
        catch_all=catch_all,
        notes=notes,
    )


_START = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)


@dataclass
class _Run:
    """A clock that sleeping moves, and the run's events in order."""

    now: datetime = _START
    events: list[str] = field(default_factory=list)
    reextractions: list[Extraction] = field(default_factory=list)
    reextraction_error: ExtractionError | None = None

    def clock(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.events.append(f"sleep {seconds:g}")
        self.now += timedelta(seconds=seconds)

    def on_wait(self) -> None:
        self.events.append("wait")

    def on_resume(self) -> None:
        self.events.append("resume")

    def reextract(self) -> Extraction:
        if self.reextraction_error is not None:
            raise self.reextraction_error
        if not self.reextractions:
            raise AssertionError("no re-extraction was expected")
        return self.reextractions.pop(0)

    def verify(
        self,
        judge: FakeJevJudge,
        extraction: Extraction,
        page: str = _PAGE,
    ) -> BatchProposals:
        loop = VerificationLoop(judge=judge, sleep=self.sleep, clock=self.clock)
        return loop.run(
            extraction,
            page,
            reextract=self.reextract,
            on_wait=self.on_wait,
            on_resume=self.on_resume,
        )


def _only(rules: tuple[RuleProposal, ...]) -> RuleProposal:
    [rule] = rules
    return rule


# -- anchoring (AC-37, AC-38, AC-48, AC-05) ----------------------------------


def test_a_rule_is_quoted_with_the_passage_its_support_rewords() -> None:
    proposals = _Run().verify(FakeJevJudge(), _extraction(_steel_can()))

    rule = _only(proposals.rules)
    assert rule.quote == _TIN_LINE
    assert rule.quote in _PAGE
    assert rule.state is RuleProposalState.PENDING


def test_a_rule_close_to_no_passage_is_dropped_outside_the_rules() -> None:
    judge = FakeJevJudge()

    proposals = _Run().verify(judge, _extraction(_steel_can(), _invented()))

    assert [r.material for r in proposals.rules] == ["steel can"]
    dropped = _only(proposals.dropped)
    assert dropped.material == "lithium battery"
    assert dropped.state is RuleProposalState.DROPPED
    assert dropped.stated_support == "Lithium batteries go in the blue cart."
    assert dropped.quote is None
    assert len(judge.calls) == 1


def test_a_copied_note_is_anchored_to_the_notes_own_passage() -> None:
    extraction = _extraction(
        _steel_can(), notes=(ExtractedNote(_NOTE, covers="Metals"),)
    )

    proposals = _Run().verify(FakeJevJudge(), extraction)

    [step] = _only(proposals.rules).steps
    assert step.quote == _NOTE


def test_a_step_borrowed_from_another_line_is_not_shown_as_supported() -> None:
    """On a line of its own page the words are real, but not about this
    item: Jev shown them as a note passes the rule (D61)."""
    judge = FakeJevJudge()
    page = f"{_PAGE}\nShipping boxes (flatten and cut to 2 ft)"
    borrowed = replace(_steel_can(), steps=("flatten and cut to 2 ft",))

    batch = _Run().verify(judge, _extraction(borrowed), page)

    [step] = _only(batch.rules).steps
    assert step.quote is None
    [call] = judge.calls
    assert "notes" not in call.state
    assert "flatten and cut to 2 ft" in call.state["rule"]


def _books(wording: str = "Books") -> RuleProposal:
    return RuleProposal.from_extracted(
        ExtractedRule(
            material="book",
            source_wording=wording,
            stated_support="Books are not accepted",
            accepted_status=AcceptedStatus.REJECTED,
            disposition=Disposition.LANDFILL,
        )
    )


_PAPER_NOT_ACCEPTED = (
    "Paper. Not Accepted: Paper towels and napkins; Wrapping paper; Books;"
    + " Plastic or wax-line to-go containers."
)


def test_a_rule_anchors_on_its_source_wording_not_its_sections_header() -> None:
    anchored = anchor_rule(SourcePassages(_PAPER_NOT_ACCEPTED), _books())

    assert anchored is not None
    rule, passage = anchored
    assert rule.quote == "Books"
    assert passage.text == "Books"


def test_a_support_close_only_to_a_stock_phrase_is_dropped() -> None:
    passages = SourcePassages(
        "If an item is not listed, do not put it in the recycling."
    )
    propane = RuleProposal.from_extracted(
        ExtractedRule(
            material="propane tank",
            source_wording="Propane tanks",
            stated_support="propane tanks go in the recycling",
            accepted_status=AcceptedStatus.ACCEPTED,
            disposition=Disposition.CURBSIDE_RECYCLE,
        )
    )

    assert anchor_rule(passages, propane) is None


def test_a_rule_whose_wording_is_not_on_the_page_anchors_on_its_support() -> (
    None
):
    passages = SourcePassages(
        _PAPER_NOT_ACCEPTED + "\nBooks are not accepted in any cart."
    )

    anchored = anchor_rule(passages, _books("Hardcover and paperback books"))

    assert anchored is not None
    assert anchored[1].text == "Books are not accepted in any cart."


def test_a_support_close_only_to_its_sections_header_is_dropped() -> None:
    passages = SourcePassages(
        "Paper. Not Accepted: Paper towels; Wrapping paper."
    )

    assert (
        anchor_rule(passages, _books("Hardcover and paperback books")) is None
    )


def test_jev_reads_the_notes_copied_into_a_rule() -> None:
    judge = FakeJevJudge()
    rule = replace(_steel_can(), steps=())
    note = ExtractedNote(_NOTE, covers="Metals. Accepted")

    proposals = _Run().verify(judge, _extraction(rule, notes=(note,)))

    [step] = _only(proposals.rules).steps
    assert step.quote == _NOTE
    [call] = judge.calls
    assert call.state["notes"] == _NOTE
    assert _NOTE.casefold() in call.state["rule"].casefold()


def test_a_note_reaches_a_rule_extracted_again() -> None:
    verdicts = iter([no] * len(RULE_QUESTIONS) + [yes] * len(RULE_QUESTIONS))

    def no_then_yes(state: Mapping[str, str], key: str) -> JevAnswer:
        return next(verdicts)(state, key)

    judge = FakeJevJudge(no_then_yes)
    rule = replace(_steel_can(), steps=())
    run = _Run()
    run.reextractions.append(_extraction(rule))

    proposals = run.verify(
        judge,
        _extraction(rule, notes=(ExtractedNote(_NOTE, covers="page"),)),
    )

    [step] = _only(proposals.rules).steps
    assert step.quote == _NOTE
    assert [call.state["notes"] for call in judge.calls] == [_NOTE, _NOTE]


# -- Jev's read (AC-06, AC-39, AC-40) -----------------------------------------


def test_jev_is_asked_exactly_the_five_rule_questions() -> None:
    judge = FakeJevJudge()

    proposals = _Run().verify(judge, _extraction(_steel_can()))

    assert set(RULE_QUESTIONS) == {
        "same_meaning",
        "accepted_status",
        "disposition",
        "steps_complete",
        "steps_supported",
    }
    [call] = judge.calls
    assert call.questions == tuple(RULE_QUESTIONS)
    read = _only(proposals.rules).jev_read
    assert read is not None
    assert read.model == JEV_TEST_MODEL
    assert set(read.answers) == set(RULE_QUESTIONS)
    assert all(a.choice == "yes" for a in read.answers.values())
    assert all(a.probability == 0.95 for a in read.answers.values())


def test_jevs_input_holds_the_passage_window_and_no_other_source_text() -> None:
    judge = FakeJevJudge()
    extraction = _extraction(
        _steel_can(), notes=(ExtractedNote(_NOTE, covers="Metals"),)
    )

    _ = _Run().verify(judge, extraction)

    [call] = judge.calls
    source_text = {
        key: value for key, value in call.state.items() if key != "rule"
    }
    assert source_text["passage"] == "\n".join([_GLASS, _METALS, _PAPER])
    assert source_text["quote"] == _TIN_LINE
    assert source_text["notes"] == _NOTE
    window = "\n".join([_GLASS, _METALS, _PAPER])
    assert all(value in window for value in source_text.values())
    assert "NO PLASTIC BAGS" not in "".join(call.state.values())
    assert "If an item is not listed" not in "".join(call.state.values())


def test_the_rule_jev_reads_is_the_models_version() -> None:
    judge = FakeJevJudge()

    _ = _Run().verify(judge, _extraction(_steel_can()))

    [call] = judge.calls
    rule = call.state["rule"]
    assert "steel can" in rule
    assert "accepted" in rule
    assert "recycling" in rule
    assert "all items should be empty and free of food residue" in rule


# -- retries (AC-41, AC-42) ---------------------------------------------------


def test_a_rejected_rule_is_extracted_again_and_kept_once_jev_agrees() -> None:
    verdicts = iter([no] * len(RULE_QUESTIONS) + [yes] * len(RULE_QUESTIONS))

    def no_then_yes(state: Mapping[str, str], key: str) -> JevAnswer:
        return next(verdicts)(state, key)

    judge = FakeJevJudge(no_then_yes)
    run = _Run()
    reworded = _steel_can(
        "tin and steel cans, like soup, fruit, vegetable, and pet food cans"
    )
    run.reextractions.append(_extraction(reworded))

    proposals = run.verify(judge, _extraction(_steel_can()))

    rule = _only(proposals.rules)
    assert rule.state is RuleProposalState.PENDING
    assert rule.stated_support == reworded.stated_support
    assert rule.jev_failures == 1
    assert rule.jev_read is not None
    assert rule.jev_read.answers["same_meaning"].choice == "yes"
    assert len(judge.calls) == 2
    assert run.reextractions == []


def test_a_rule_jev_rejects_three_times_is_kept_as_failed_with_its_read() -> (
    None
):
    judge = FakeJevJudge(no)
    run = _Run()
    run.reextractions.extend(
        [_extraction(_steel_can()), _extraction(_steel_can())]
    )

    proposals = run.verify(judge, _extraction(_steel_can()))

    rule = _only(proposals.rules)
    assert MAX_JEV_FAILURES == 3
    assert rule.state is RuleProposalState.FAILED
    assert rule.jev_failures == 3
    assert rule.jev_read is not None
    assert rule.jev_read.answers["same_meaning"].choice == "no"
    assert len(judge.calls) == 3
    assert run.reextractions == []


def test_a_failed_second_extraction_keeps_the_rules_jev_passed() -> None:
    def passes_glass(state: Mapping[str, str], key: str) -> JevAnswer:
        glass = "glass jar" in state["rule"]
        return (yes if glass else no)(state, key)

    run = _Run(reextraction_error=ExtractionError("connection dropped"))
    glass_jar = dataclasses.replace(
        _steel_can(support=_GLASS), material="glass jar", source_wording=_GLASS
    )
    extraction = _extraction(glass_jar, _steel_can())

    proposals = run.verify(FakeJevJudge(passes_glass), extraction)

    assert [(r.material, r.state) for r in proposals.rules] == [
        ("glass jar", RuleProposalState.PENDING),
        ("steel can", RuleProposalState.FAILED),
    ]


def test_an_answer_below_the_threshold_is_a_rejection() -> None:
    def unsure(_state: Mapping[str, str], _key: str) -> JevAnswer:
        return JevAnswer("yes", 0.79, {"yes": 0.79, "no": 0.21})

    judge = FakeJevJudge(unsure)
    run = _Run()
    run.reextractions.extend(
        [_extraction(_steel_can()), _extraction(_steel_can())]
    )

    proposals = run.verify(judge, _extraction(_steel_can()))

    assert _only(proposals.rules).state is RuleProposalState.FAILED


def test_a_yes_at_exactly_the_threshold_keeps_the_rule() -> None:
    def sure_enough(_state: Mapping[str, str], _key: str) -> JevAnswer:
        return JevAnswer(
            "yes", JEV_THRESHOLD, {"yes": JEV_THRESHOLD, "no": 0.2}
        )

    judge = FakeJevJudge(sure_enough)

    proposals = _Run().verify(judge, _extraction(_steel_can()))

    rule = _only(proposals.rules)
    assert rule.state is RuleProposalState.PENDING
    assert rule.jev_failures == 0
    assert len(judge.calls) == 1


def test_a_choice_outside_the_options_is_a_rejection() -> None:
    def off_script(_state: Mapping[str, str], _key: str) -> JevAnswer:
        return JevAnswer("Yes", 0.95, {"Yes": 0.95, "no": 0.05})

    judge = FakeJevJudge(off_script)
    run = _Run()
    run.reextractions.extend(
        [_extraction(_steel_can()), _extraction(_steel_can())]
    )

    proposals = run.verify(judge, _extraction(_steel_can()))

    assert _only(proposals.rules).state is RuleProposalState.FAILED


def test_an_alias_answered_outside_the_options_is_rejected() -> None:
    def off_script(_state: Mapping[str, str], _key: str) -> JevAnswer:
        return JevAnswer("maybe", 0.95, {"maybe": 0.95})

    judge = FakeJevJudge(off_script)

    proposals = _Run().verify(judge, _extraction(aliases=(_SOUP_CAN,)))

    [alias] = proposals.aliases
    assert alias.state is AliasProposalState.JEV_REJECTED


def _no_to(rejected_key: str) -> Callable[[Mapping[str, str], str], JevAnswer]:
    def decide(state: Mapping[str, str], key: str) -> JevAnswer:
        return no(state, key) if key == rejected_key else yes(state, key)

    return decide


def test_one_no_among_the_rule_answers_rejects_the_rule() -> None:
    judge = FakeJevJudge(_no_to("disposition"))
    run = _Run()
    run.reextractions.extend(
        [_extraction(_steel_can()), _extraction(_steel_can())]
    )

    proposals = run.verify(judge, _extraction(_steel_can()))

    rule = _only(proposals.rules)
    assert rule.state is RuleProposalState.FAILED
    assert rule.jev_failures == 3
    assert rule.jev_read is not None
    assert rule.jev_read.answers["same_meaning"].choice == "yes"
    assert rule.jev_read.answers["disposition"].choice == "no"
    assert len(judge.calls) == 3


def test_one_unsure_yes_among_the_rule_answers_rejects_the_rule() -> None:
    def unsure_of_disposition(state: Mapping[str, str], key: str) -> JevAnswer:
        if key == "disposition":
            return JevAnswer("yes", 0.79, {"yes": 0.79, "no": 0.21})
        return yes(state, key)

    judge = FakeJevJudge(unsure_of_disposition)
    run = _Run()
    run.reextractions.extend(
        [_extraction(_steel_can()), _extraction(_steel_can())]
    )

    proposals = run.verify(judge, _extraction(_steel_can()))

    rule = _only(proposals.rules)
    assert rule.state is RuleProposalState.FAILED
    assert rule.jev_failures == 3


def test_a_rule_missing_from_the_re_extraction_is_asked_about_again() -> None:
    judge = FakeJevJudge(no)
    run = _Run()
    run.reextractions.extend([_extraction(), _extraction()])

    proposals = run.verify(judge, _extraction(_steel_can()))

    rule = _only(proposals.rules)
    assert rule.state is RuleProposalState.FAILED
    assert rule.quote == _TIN_LINE
    assert len(judge.calls) == 3


def test_a_re_extracted_version_close_to_no_passage_is_dropped() -> None:
    judge = FakeJevJudge(no)
    run = _Run()
    run.reextractions.append(
        _extraction(
            replace(
                _steel_can("Steel cans go to the scrap yard on Fridays."),
                source_wording="Steel cans: scrap yard, Fridays",
            )
        )
    )

    proposals = run.verify(judge, _extraction(_steel_can()))

    assert proposals.rules == ()
    assert _only(proposals.dropped).state is RuleProposalState.DROPPED


# -- aliases (AC-47, AC-49, AC-50, AC-51) -------------------------------------

_SOUP_CAN = ExtractedAlias("steel can", "soup can", "Soup cans are steel.")


def test_jev_is_asked_exactly_the_two_alias_questions() -> None:
    judge = FakeJevJudge()

    proposals = _Run().verify(judge, _extraction(aliases=(_SOUP_CAN,)))

    assert set(ALIAS_QUESTIONS) == {"names_material", "means_this_material"}
    [call] = judge.calls
    assert call.questions == tuple(ALIAS_QUESTIONS)
    assert "soup can" in call.state["alias"]
    assert "steel can" in call.state["material"]
    assert "aluminum can" in call.state["siblings"]
    [alias] = proposals.aliases
    assert alias.state is AliasProposalState.PENDING
    assert alias.jev_read is not None
    assert set(alias.jev_read.answers) == set(ALIAS_QUESTIONS)


def test_a_rejected_alias_is_kept_once_marked_rejected_with_its_read() -> None:
    judge = FakeJevJudge(no)
    run = _Run()
    run.reextractions.extend(
        [
            _extraction(_steel_can(), aliases=(_SOUP_CAN,)),
            _extraction(_steel_can(), aliases=(_SOUP_CAN,)),
        ]
    )

    proposals = run.verify(
        judge, _extraction(_steel_can(), aliases=(_SOUP_CAN,))
    )

    [alias] = proposals.aliases
    assert alias.state is AliasProposalState.JEV_REJECTED
    assert alias.jev_read is not None
    assert alias.jev_read.answers["means_this_material"].choice == "no"
    alias_calls = [c for c in judge.calls if "alias" in c.state]
    assert len(alias_calls) == 1


def test_one_no_among_the_alias_answers_rejects_the_alias() -> None:
    judge = FakeJevJudge(_no_to("means_this_material"))

    proposals = _Run().verify(judge, _extraction(aliases=(_SOUP_CAN,)))

    [alias] = proposals.aliases
    assert alias.state is AliasProposalState.JEV_REJECTED
    assert alias.jev_read is not None
    assert alias.jev_read.answers["names_material"].choice == "yes"
    assert alias.jev_read.answers["means_this_material"].choice == "no"


# -- the catch-all (AC-52, AC-53) ---------------------------------------------


def test_the_catch_all_is_quoted_from_the_source_and_never_sent_to_jev() -> (
    None
):
    judge = FakeJevJudge()

    proposals = _Run().verify(
        judge,
        _extraction(catch_all="if an item isn't listed, don't recycle it"),
    )

    [catch_all] = proposals.catch_alls
    assert catch_all.quote == (
        "If an item is not listed, do not put it in the recycling."
    )
    assert judge.calls == []


# -- outages (AC-43, AC-44, AC-45, TR-08) ------------------------------------


def test_an_outage_waits_before_sleeping_and_resumes_the_same_rule() -> None:
    judge = FakeJevJudge(outages=3)
    run = _Run()

    proposals = run.verify(judge, _extraction(_steel_can()))

    assert run.events == ["wait", "sleep 2", "sleep 4", "sleep 8", "resume"]
    rule = _only(proposals.rules)
    assert rule.state is RuleProposalState.PENDING
    assert rule.jev_failures == 0
    assert rule.jev_read is not None


def test_the_wait_between_tries_doubles_to_at_most_five_minutes() -> None:
    judge = FakeJevJudge(outages=12)
    run = _Run()

    _ = run.verify(judge, _extraction(_steel_can()))

    sleeps = [e for e in run.events if e.startswith("sleep")]
    assert sleeps == [
        "sleep 2",
        "sleep 4",
        "sleep 8",
        "sleep 16",
        "sleep 32",
        "sleep 64",
        "sleep 128",
        "sleep 256",
        "sleep 300",
        "sleep 300",
        "sleep 300",
        "sleep 300",
    ]


def test_a_run_that_has_waited_24_hours_fails_on_its_next_try() -> None:
    judge = FakeJevJudge(outages=1_000_000)
    run = _Run()

    with pytest.raises(JevOutageError):
        _ = run.verify(judge, _extraction(_steel_can()))

    assert run.now - _START >= timedelta(hours=24)
    assert run.now - _START < timedelta(hours=24, seconds=300)
    assert run.events.count("wait") == 1
    assert "resume" not in run.events
    assert judge.calls == []


def test_the_24_hours_count_across_proposals_while_jev_flaps() -> None:
    run = _Run()
    answered: list[datetime] = []

    def answer(state: Mapping[str, str], key: str) -> JevAnswer:
        answered.append(run.now)
        return yes(state, key)

    def down() -> bool:
        last = answered[-1] if answered else _START
        return run.now - last < timedelta(hours=23)

    judge = FakeJevJudge(answer, down=down)

    with pytest.raises(JevOutageError):
        _ = run.verify(judge, _extraction(_steel_can(), aliases=(_SOUP_CAN,)))

    assert len(judge.calls) == 1
    assert run.now - _START >= timedelta(hours=24)
    assert run.now - _START < timedelta(hours=24, seconds=300)
    assert [e for e in run.events if not e.startswith("sleep")] == [
        "wait",
        "resume",
        "wait",
    ]


def test_an_outage_ends_once_jev_answers_a_first_try() -> None:
    run = _Run()
    answered: list[datetime] = []

    def answer(state: Mapping[str, str], key: str) -> JevAnswer:
        answered.append(run.now)
        return yes(state, key)

    def down() -> bool:
        match len(judge.calls):
            case 0:
                return run.now < _START + timedelta(hours=1)
            case 2:
                return run.now < answered[-1] + timedelta(hours=23.5)
            case _:
                return False

    judge = FakeJevJudge(answer, down=down)
    pop_can = ExtractedAlias("aluminum can", "pop can", "Pop is in aluminum.")

    proposals = run.verify(
        judge, _extraction(_steel_can(), aliases=(_SOUP_CAN, pop_can))
    )

    assert run.now - _START > timedelta(hours=24)
    assert len(judge.calls) == 3
    assert _only(proposals.rules).state is RuleProposalState.PENDING
    assert [e for e in run.events if not e.startswith("sleep")] == [
        "wait",
        "resume",
        "wait",
        "resume",
    ]


def test_a_lasting_failure_fails_the_run_at_once() -> None:
    judge = FakeJevJudge(outages=1, failure=JevUnavailable("HTTP 401: bad key"))
    run = _Run()

    with pytest.raises(JevUnavailable, match="HTTP 401"):
        _ = run.verify(judge, _extraction(_steel_can()))

    assert run.events == []


def test_jev_reads_a_table_rows_table_title() -> None:
    """A row means little without its table's title (MRL, AML, neither)."""
    title = "Table 21: Minimum Recyclables List and Collection Method"
    rows = [f"Row {n} Filler material {n} Curbside" for n in range(6)]
    row = "Paper Newspaper, Newsprint Curbside"
    passages = SourcePassages("\n".join([title, *rows, row]))
    newspaper = RuleProposal.from_extracted(
        ExtractedRule(
            material="newspaper",
            source_wording=row,
            stated_support="Newspaper is on the Minimum Recyclables List.",
            accepted_status=AcceptedStatus.ACCEPTED,
            disposition=Disposition.CURBSIDE_RECYCLE,
        )
    )
    anchored = anchor_rule(passages, newspaper)
    assert anchored is not None
    rule, passage = anchored

    state = rule_state(passages, passage, rule)

    assert title not in state["passage"]
    assert state["table"] == title


def test_jev_reads_a_row_with_cells_as_a_sentence_of_its_headings() -> None:
    """A row's cells, named by their column headings, say what "Curbside"
    is about."""
    source = "\n".join(
        [
            "Table 21: Minimum Recyclables List and Collection Method",
            "Material Class\tCovered Material Category\tCollection Method",
            "Metal\tSteel Containers\tCurbside",
        ]
    )
    passages = SourcePassages(source)
    steel = RuleProposal.from_extracted(
        ExtractedRule(
            material="steel container",
            source_wording="Steel Containers Curbside",
            stated_support="Steel containers are collected curbside.",
            accepted_status=AcceptedStatus.ACCEPTED,
            disposition=Disposition.CURBSIDE_RECYCLE,
        )
    )
    anchored = anchor_rule(passages, steel)
    assert anchored is not None
    rule, passage = anchored

    state = rule_state(passages, passage, rule)

    assert rule.quote == "Steel Containers\tCurbside"
    assert state["quote"] == rule.quote
    assert state["table"] == (
        "Table 21: Minimum Recyclables List and Collection Method."
        + " Material Class is Metal; Covered Material Category is Steel"
        + " Containers; Collection Method is Curbside."
    )


def test_jev_reads_the_title_when_a_rows_cells_do_not_fit_its_header() -> None:
    title = "Table 21: Minimum Recyclables List and Collection Method"
    source = "\n".join(
        [
            title,
            "Material Class\tCovered Material Category\tCollection Method",
            "Metal\tSteel Containers Curbside",
        ]
    )
    passages = SourcePassages(source)
    steel = RuleProposal.from_extracted(
        ExtractedRule(
            material="steel container",
            source_wording="Steel Containers Curbside",
            stated_support="Steel containers are collected curbside.",
            accepted_status=AcceptedStatus.ACCEPTED,
            disposition=Disposition.CURBSIDE_RECYCLE,
        )
    )
    anchored = anchor_rule(passages, steel)
    assert anchored is not None
    rule, passage = anchored

    assert rule_state(passages, passage, rule)["table"] == title


def _mirror(disposition: Disposition) -> RuleProposal:
    return RuleProposal.from_extracted(
        ExtractedRule(
            material="mirror",
            source_wording="Mirrors",
            stated_support="Mirrors are not accepted.",
            accepted_status=AcceptedStatus.REJECTED,
            disposition=disposition,
        )
    )


def test_jev_is_not_asked_where_an_item_goes_when_the_rule_names_no_place() -> (
    None
):
    """No passage can support "unknown", so asking would fail every such
    rule."""
    asked = rule_questions(_mirror(Disposition.UNKNOWN))

    assert set(asked) == {"same_meaning", "accepted_status", "steps_complete"}
    assert "disposition" in rule_questions(_mirror(Disposition.LANDFILL))


def test_jev_is_not_asked_whether_steps_are_supported_when_there_are_none() -> (
    None
):
    none = _mirror(Disposition.LANDFILL)
    allowed = ProposedStep("Staples are accepted.", kind=StepKind.ALLOWED)
    step = ProposedStep("remove the frame")

    def asked(*steps: ProposedStep) -> bool:
        rule = dataclasses.replace(none, steps=steps)
        return "steps_supported" in rule_questions(rule)

    assert not asked()
    assert not asked(allowed)
    assert asked(allowed, step)


def test_a_rule_naming_no_place_passes_on_the_other_three_questions() -> None:
    judge = FakeJevJudge()
    mirror = ExtractedRule(
        material="mirror",
        source_wording="Mirrors",
        stated_support="Mirrors are not accepted.",
        accepted_status=AcceptedStatus.REJECTED,
        disposition=Disposition.UNKNOWN,
    )

    proposals = _Run().verify(
        judge, _extraction(mirror), "Glass\nNot Accepted\nMirrors"
    )

    [call] = judge.calls
    assert "disposition" not in call.questions
    assert _only(proposals.rules).state is RuleProposalState.PENDING


def test_jev_is_told_the_page_and_the_list_an_item_is_on() -> None:
    passages = SourcePassages("Glass\nNot Accepted\nCeramics\nMirrors")
    anchored = anchor_rule(passages, _mirror(Disposition.UNKNOWN))
    assert anchored is not None
    rule, passage = anchored

    state = rule_state(
        passages, passage, rule, source_title="Accepted for Recycling"
    )

    assert state["source"] == "Accepted for Recycling"
    assert state["list"] == (
        "The quoted item is on this list: Glass, Not Accepted."
    )
    assert "source" not in rule_state(passages, passage, rule)


def _napkin_rule(material: str) -> ExtractedRule:
    return ExtractedRule(
        material=material,
        source_wording="Paper towels and napkins",
        stated_support="Paper towels and napkins are not accepted.",
        accepted_status=AcceptedStatus.REJECTED,
        disposition=Disposition.LANDFILL,
    )


def test_jev_is_told_which_of_a_lines_items_the_rule_is_about() -> None:
    judge = FakeJevJudge()

    _ = _Run().verify(
        judge,
        _extraction(
            _napkin_rule("paper towel"), _napkin_rule("napkin"), _steel_can()
        ),
        f"{_METALS}\nPaper\nNot Accepted\nPaper towels and napkins",
    )

    towel, napkin, can = judge.calls
    assert '"Paper towels"' in towel.state["item"]
    assert '"napkins"' in napkin.state["item"]
    assert "item" not in can.state


_CUPS_PAGE = "\n".join(
    [
        "Plastics",
        "Accepted",
        "We accept plastic containers, like bottles and cups.",
        "Plastic cups",
        "Not Accepted",
        "Foam cups",
    ]
)


def _container(material: str, wording: str) -> ExtractedRule:
    return ExtractedRule(
        material=material,
        source_wording=wording,
        stated_support=f"The source accepts {wording.lower()}.",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
    )


_GENERAL = "We accept plastic containers, like bottles and cups."


@pytest.mark.parametrize("general_first", [True, False])
def test_of_two_rules_saying_the_same_the_items_own_line_is_kept(
    *, general_first: bool
) -> None:
    general = [
        _container("plastic bottle", _GENERAL),
        _container("plastic cup", _GENERAL),
    ]
    listed = [_container("plastic cup", "Plastic cups")]
    rules = general + listed if general_first else listed + general

    batch = _Run().verify(FakeJevJudge(), _extraction(*rules), _CUPS_PAGE)

    quotes = {r.material: r.quote for r in batch.rules}
    assert len(batch.rules) == len(quotes)
    assert quotes["plastic cup"] == "Plastic cups"
    assert quotes["plastic bottle"] == _GENERAL


def test_the_item_left_on_a_shared_line_is_still_named_to_jev() -> None:
    judge = FakeJevJudge()
    rules = (
        _container("plastic bottle", _GENERAL),
        _container("plastic cup", _GENERAL),
        _container("plastic cup", "Plastic cups"),
    )

    _ = _Run().verify(judge, _extraction(*rules), _CUPS_PAGE)

    bottle, cup = judge.calls
    assert '"plastic bottles"' in bottle.state["item"]
    assert "item" not in cup.state


def test_each_item_of_a_list_is_quoted_alone_after_jev_read_the_line() -> None:
    judge = FakeJevJudge()
    line = "Plastic Bottles, Plastic Cups"
    rules = (
        _container("plastic bottle", line),
        _container("plastic cup", line),
    )

    batch = _Run().verify(judge, _extraction(*rules), f"We take\n{line}")

    assert [r.quote for r in batch.rules] == ["Plastic Bottles", "Plastic Cups"]
    assert {call.state["quote"] for call in judge.calls} == {line}


def test_a_repeat_leaves_its_steps_to_the_rule_kept() -> None:
    general = _container("plastic cup", _GENERAL)
    listed = _container("plastic cup", "Plastic cups (rinse them out)")
    page = _CUPS_PAGE.replace("Plastic cups", "Plastic cups (rinse them out)")
    plain = _container("plastic cup", "Plastic cups (rinse them out)")
    rinse = dataclasses.replace(listed, steps=("rinse them out",))

    batch = _Run().verify(
        FakeJevJudge(), _extraction(general, plain, rinse), page
    )

    assert [s.quote for s in _only(batch.rules).steps] == ["rinse them out"]


@pytest.mark.parametrize("both_say_it", [True, False])
def test_a_repeats_step_keeps_its_source_on_the_rule_kept(
    both_say_it: bool,
) -> None:
    line = "Bottles, cups and tubs (please remove the caps and rinse well)"
    steps = ("remove the caps",)
    general = [
        dataclasses.replace(_container(material, line), steps=steps)
        for material in ("plastic bottle", "plastic cup")
    ]
    listed = dataclasses.replace(
        _container("plastic cup", "Plastic cups"),
        steps=steps if both_say_it else (),
    )

    batch = _Run().verify(
        FakeJevJudge(),
        _extraction(*general, listed),
        f"{line}\nPlastic cups",
    )

    [cup] = [r for r in batch.rules if r.material == "plastic cup"]
    assert cup.quote == "Plastic cups"
    [step] = cup.steps
    assert step.quote is not None
    assert step.quote in line


def test_a_rule_extracted_again_as_a_kept_one_is_not_proposed_twice() -> None:
    bottle = _container("plastic bottle", _GENERAL)
    accepted = _container("plastic cup", _GENERAL)
    rejected = dataclasses.replace(
        _container("plastic cup", "Plastic cups"),
        accepted_status=AcceptedStatus.REJECTED,
    )
    judge = FakeJevJudge(
        lambda state, _: (
            no if "Accepted status: rejected" in state["rule"] else yes
        )(state, "")
    )

    batch = _Run(
        reextractions=[_extraction(_container("plastic cup", "Plastic cups"))]
    ).verify(judge, _extraction(bottle, accepted, rejected), _CUPS_PAGE)

    assert [(r.material, r.quote) for r in batch.rules] == [
        ("plastic bottle", _GENERAL),
        ("plastic cup", "Plastic cups"),
    ]


def test_two_rules_that_disagree_on_an_item_are_both_kept() -> None:
    accepted = _container("plastic cup", _GENERAL)
    rejected = dataclasses.replace(
        _container("plastic cup", "Plastic cups"),
        accepted_status=AcceptedStatus.REJECTED,
        disposition=Disposition.LANDFILL,
    )

    batch = _Run().verify(
        FakeJevJudge(), _extraction(accepted, rejected), _CUPS_PAGE
    )

    assert [r.accepted_status for r in batch.rules] == [
        AcceptedStatus.ACCEPTED,
        AcceptedStatus.REJECTED,
    ]


def test_jev_reads_what_may_stay_on_an_item_apart_from_its_steps() -> None:
    page = "Paper bags\nStaples and tape are accepted."
    judge = FakeJevJudge()
    note = ExtractedNote(
        "Staples and tape are accepted.", "page", kind=StepKind.ALLOWED
    )

    batch = _Run().verify(
        judge,
        dataclasses.replace(
            _extraction(_container("paper bag", "Paper bags")), notes=(note,)
        ),
        page,
    )

    [call] = judge.calls
    assert "Preparation steps: none" in call.state["rule"]
    assert (
        "May stay on the item: Staples and tape are accepted."
        in call.state["rule"]
    )
    assert [s.kind for s in _only(batch.rules).steps] == [StepKind.ALLOWED]


def test_steps_split_out_of_one_instruction_are_one_step() -> None:
    line = "Shipping boxes (flatten and cut to 2 ft)"
    passages = SourcePassages(line)
    rule = RuleProposal.from_extracted(
        ExtractedRule(
            material="cardboard box",
            source_wording=line,
            stated_support="Shipping boxes are accepted.",
            accepted_status=AcceptedStatus.ACCEPTED,
            disposition=Disposition.CURBSIDE_RECYCLE,
            steps=("flatten and cut", "cut to 2 ft"),
        )
    )

    anchored = anchor_rule(passages, rule)

    assert anchored is not None
    [step] = anchored[0].steps
    assert step.stated_support == "flatten and cut; cut to 2 ft"
    assert step.quote == "flatten and cut to 2 ft"


def test_a_rejected_item_sent_to_trash_carries_the_throw_out_line() -> None:
    line = "When in doubt, throw it out!"
    passages = SourcePassages(f"{line}\nGlass\nNot Accepted\nMirrors")

    def state(rule: RuleProposal) -> dict[str, str]:
        anchored = anchor_rule(passages, rule)
        assert anchored is not None
        return rule_state(passages, anchored[1], anchored[0])

    assert state(_mirror(Disposition.LANDFILL))["not_taken"] == line
    assert "not_taken" not in state(_mirror(Disposition.UNKNOWN))


def test_only_the_when_in_doubt_line_is_the_throw_out_line() -> None:
    """A line about one item, or a warning, says nothing of the rest."""
    about_one = "\n".join(
        [
            "Batteries start fires, so never throw them away.",
            "If a pizza box is greasy, throw it out.",
        ]
    )
    line = "When in doubt, throw it out!"

    assert SourcePassages(about_one).throw_out_line() is None
    assert SourcePassages(f"{about_one}\n{line}").throw_out_line() == line


def test_jev_is_still_asked_where_an_accepted_item_of_no_place_goes() -> None:
    rule = dataclasses.replace(
        _mirror(Disposition.UNKNOWN), accepted_status=AcceptedStatus.ACCEPTED
    )

    assert "disposition" in rule_questions(rule)


def _listed(material: str, line: str = "Postcards") -> RuleProposal:
    return RuleProposal(
        material=material,
        source_wording=line,
        stated_support=line,
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        quote=line,
    )


def test_a_name_the_line_gives_an_item_is_proposed_as_its_alias() -> None:
    [alias] = line_aliases([_listed("paper postcard")], ())

    assert (alias.material, alias.alias) == ("paper postcard", "postcard")
    assert alias.state is AliasProposalState.PENDING


def test_a_line_name_already_proposed_or_shared_is_not_proposed() -> None:
    paper, plastic = _listed("paper postcard"), _listed("plastic postcard")
    proposed = AliasProposal("paper postcard", "Postcards", "short name")

    assert line_aliases([paper], [proposed]) == ()
    assert line_aliases([paper, plastic], ()) == ()


def test_jevs_doubt_does_not_hold_back_a_name_the_page_itself_uses() -> None:
    mirror = ExtractedRule(
        material="glass mirror",
        source_wording="Mirrors",
        stated_support="Mirrors",
        accepted_status=AcceptedStatus.REJECTED,
        disposition=Disposition.LANDFILL,
    )
    guess = ExtractedAlias("glass mirror", "looking glass", "a guess")
    judge = FakeJevJudge(
        lambda state, question: (no if "alias" in state else yes)(
            state, question
        )
    )

    proposals = _Run().verify(
        judge, _extraction(mirror, aliases=(guess,)), page="Mirrors\n"
    )

    assert {a.alias: a.state for a in proposals.aliases} == {
        "looking glass": AliasProposalState.JEV_REJECTED,
        "mirror": AliasProposalState.PENDING,
    }
    assert all(a.jev_read is not None for a in proposals.aliases)


def test_jev_reads_a_pair_as_two_items_and_the_rule_keeps_the_pages_quote() -> (
    None
):
    line = "Dairy, Meat & Bones"
    passages = SourcePassages(f"Compost these items\n{line}\nCarne y huesos")
    anchored = anchor_rule(passages, _listed("bone", line))
    assert anchored is not None
    rule, passage = anchored

    state = rule_state(
        passages, passage, rule, materials=("dairy", "meat", "bone")
    )

    assert state["quote"] == "Dairy, Meat, Bones"
    assert "Meat & Bones" not in state["passage"]
    assert 'the one it calls "Bones"' in state["item"]
    assert rule.quote == line
