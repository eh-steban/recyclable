"""Notes the model lists once, copied into the rules they cover (D52)."""

import dataclasses

import pytest

from src.domain.ingestion.anchoring import SourcePassages
from src.domain.ingestion.extraction_llm import ExtractedNote, ExtractedRule
from src.domain.ingestion.notes import anchor_notes
from src.domain.ingestion.proposals import RuleProposal
from src.domain.ingestion.verification import anchor_rule
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition

_SIZE = (
    "if an item is smaller than the palm of your hand, it's too small to"
    + " recycle"
)
_EMPTY = "All items should be empty and free of food residue."
_PAGE = "\n".join(
    [
        f"2 inches or larger: {_SIZE}.",
        f"Metals. Accepted: Aluminum beverage cans; Steel cans. {_EMPTY}",
        "Metals. Not Accepted: Scrap metal; Metal hangers.",
        "Glass. Accepted: Beverage bottles; Glass jars.",
    ]
)
_PAGE_NOTE = ExtractedNote(wording=_SIZE, covers="page")
_METALS_NOTE = ExtractedNote(wording=_EMPTY, covers="Metals. Accepted")


def _rule(
    material: str,
    wording: str,
    steps: tuple[str, ...] = (),
    status: AcceptedStatus = AcceptedStatus.ACCEPTED,
) -> RuleProposal:
    return RuleProposal.from_extracted(
        ExtractedRule(
            material=material,
            source_wording=wording,
            stated_support=f"The source lists {wording.lower()}.",
            accepted_status=status,
            disposition=Disposition.CURBSIDE_RECYCLE,
            steps=steps,
        )
    )


_CAN = _rule("aluminum can", "Aluminum beverage cans")
_SCRAP = _rule("scrap metal", "Scrap metal")
_JAR = _rule("glass jar", "Glass jars")


def _step_quotes(rule: RuleProposal, *notes: ExtractedNote) -> list[str | None]:
    passages = SourcePassages(_PAGE)
    anchored = anchor_rule(passages, rule, notes=anchor_notes(passages, notes))
    assert anchored is not None
    return [step.quote for step in anchored[0].steps]


def test_a_page_note_is_copied_into_every_accepted_rule() -> None:
    for rule in (_CAN, _SCRAP, _JAR):
        assert _step_quotes(rule, _PAGE_NOTE) == [f"{_SIZE}."]


def test_a_rejected_rule_takes_no_notes() -> None:
    rejected = _rule(
        "metal hanger", "Metal hangers", status=AcceptedStatus.REJECTED
    )

    assert _step_quotes(rejected, _PAGE_NOTE) == []


def test_a_section_note_is_copied_only_into_its_sections_rules() -> None:
    assert _step_quotes(_CAN, _METALS_NOTE) == [_EMPTY]
    assert _step_quotes(_SCRAP, _METALS_NOTE) == []
    assert _step_quotes(_JAR, _METALS_NOTE) == []


def test_a_heading_shared_by_two_sections_covers_both() -> None:
    note = ExtractedNote(wording=_EMPTY, covers="Metals")

    assert _step_quotes(_CAN, note) == [_EMPTY]
    assert _step_quotes(_SCRAP, note) == [_EMPTY]
    assert _step_quotes(_JAR, note) == []


def test_a_copied_note_keeps_the_notes_wording_and_its_source_span() -> None:
    passages = SourcePassages(_PAGE)
    anchored = anchor_rule(
        passages,
        _CAN,
        notes=anchor_notes(
            passages, [ExtractedNote("all items should be empty", "page")]
        ),
    )
    assert anchored is not None

    [step] = anchored[0].steps
    assert step.stated_support == "all items should be empty"
    assert step.quote == "All items should be empty and free of food residue."


def test_a_rules_own_steps_come_first_and_a_note_is_never_doubled() -> None:
    rule = _rule("aluminum can", "Aluminum beverage cans", ("rinse it", _EMPTY))

    quotes = _step_quotes(rule, _METALS_NOTE, _PAGE_NOTE)

    assert quotes[1:] == [_EMPTY, f"{_SIZE}."]


def test_a_note_close_to_no_passage_is_copied_nowhere() -> None:
    note = ExtractedNote("Lithium batteries go to the fire station.", "page")

    assert _step_quotes(_CAN, note) == []


def test_a_section_heading_not_on_the_page_covers_no_rule() -> None:
    note = ExtractedNote(wording=_EMPTY, covers="Batteries")

    assert _step_quotes(_CAN, note) == []


_LINED_PAGE = "\n".join(
    [
        f"2 inches or larger: {_SIZE}.",
        "Metals",
        "Accepted",
        "Aluminum beverage cans",
        _EMPTY,
        "Not Accepted",
        "Scrap metal",
        "Glass",
        "Accepted",
        "Glass jars",
        "Not Accepted",
        "Mirrors",
        "Paper",
        "Accepted",
        "Paper bags",
        "Not Accepted",
        "Paper plates",
        "Why do I have to rinse jars?",
        "Rinse every jar.",
        "Can I recycle foil?",
        "Foil trays are accepted.",
    ]
)


def _lined_step_quotes(
    rule: RuleProposal, note: ExtractedNote
) -> list[str | None]:
    passages = SourcePassages(_LINED_PAGE)
    anchored = anchor_rule(passages, rule, notes=anchor_notes(passages, [note]))
    assert anchored is not None
    return [step.quote for step in anchored[0].steps]


@pytest.mark.parametrize(
    "covers", ["Metals", "metals:", "Accepted", "Metals. Accepted"]
)
def test_a_heading_on_its_own_line_covers_the_lines_under_it(
    covers: str,
) -> None:
    note = ExtractedNote(wording=_EMPTY, covers=covers)

    assert _lined_step_quotes(_CAN, note) == [_EMPTY]
    assert _lined_step_quotes(_JAR, note) == []


def test_a_heading_covers_no_line_that_only_begins_with_its_word() -> None:
    """ "Paper" is the section, not the line "Paper plates"; "Glass" is not
    the line "Glass jars" of another section."""
    note = ExtractedNote(wording=_SIZE, covers="Paper")

    bag = _rule("paper bag", "Paper bags")
    assert _lined_step_quotes(bag, note) == [f"{_SIZE}."]
    assert _lined_step_quotes(_JAR, note) == []


def test_a_question_covers_its_answer_and_no_more() -> None:
    note = ExtractedNote("Rinse every jar.", "Why do I have to rinse jars?")

    foil = _rule("foil tray", "Foil trays are accepted.")
    assert _lined_step_quotes(foil, note) == []
    assert _lined_step_quotes(_JAR, note) == []


def test_an_attached_item_takes_no_notes() -> None:
    staple = dataclasses.replace(_CAN, qualifier="attached to paper")

    assert _step_quotes(staple, _PAGE_NOTE) == []


def test_a_note_naming_materials_is_copied_only_into_their_rules() -> None:
    bottles_only = ExtractedNote(
        wording=_SIZE, covers="page", materials=("Glass Jar",)
    )

    assert _step_quotes(_JAR, bottles_only) == [f"{_SIZE}."]
    assert _step_quotes(_CAN, bottles_only) == []
