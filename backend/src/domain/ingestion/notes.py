"""Notes: lines that cover a section or the whole page (D52).

The model lists each note once; code anchors it and copies it into the
steps of every rule it covers, before Jev reads the rule (D30). A note
covers the page, or the rules whose passage lies in the section its
heading leads (`SourcePassages.section`); either way only the items of
the classes it names, by the taxonomy (D58).
"""

import dataclasses
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from src.domain.ingestion.anchoring import (
    ANCHOR_MIN_RATIO,
    Passage,
    SourcePassages,
)
from src.domain.ingestion.extraction_llm import (
    NOTE_COVERS_PAGE,
    ExtractedNote,
    StepKind,
)
from src.domain.ingestion.proposals import (
    ProposedStep,
    RuleProposal,
    RuleProposalState,
)
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition
from src.domain.knowledge_base.taxonomy import (
    Kind,
    belongs,
    classes_named,
    kind_of,
)
from src.domain.knowledge_base.words import words_of
from src.domain.quote_normalize import same_words

logger = logging.getLogger(__name__)

# D48: how extraction qualifies an item that rides on another material.
_ATTACHED: Final = "attached to "


@dataclass(frozen=True, slots=True)
class AnchoredNote:
    wording: str
    passage: Passage
    # The lines of the section it covers; None when it covers the page.
    section: tuple[Passage, ...] | None
    # Empty when the note covers every rule in its scope.
    materials: tuple[Kind, ...] = ()
    kind: StepKind = StepKind.PREPARE

    def covers(self, passage: Passage, material: str) -> bool:
        """A section says what its items are made of, so there an item
        whose name does not ("clam-shell") still belongs to the class."""
        item = kind_of(material)
        if self.materials and not any(
            belongs(item, wider, unsaid=self.section is not None)
            for wider in self.materials
        ):
            return False
        if self.section is None:
            return True
        return any(
            line.start <= passage.start < line.end for line in self.section
        )


def _reach(materials: tuple[Kind, ...], wording: str) -> tuple[Kind, ...]:
    """The classes a note covers. When its words speak of all of a class
    ("all containers") and the model lists only some of its items, the
    words win, unless the list or the words are narrower than the class: a
    note on plastic bottles, or on "all pizza boxes", stays there."""
    if not materials:
        return classes_named(wording)
    if any(kind.made_of for kind in (*materials, kind_of(wording))):
        return materials
    wider = tuple(
        whole
        for whole in classes_named(wording, whole=True)
        if all(belongs(m, whole) for m in materials)
    )
    return tuple(dict.fromkeys((*materials, *wider)))


def anchor_notes(
    passages: SourcePassages,
    notes: Iterable[ExtractedNote],
    min_ratio: float = ANCHOR_MIN_RATIO,
) -> tuple[AnchoredNote, ...]:
    """Each note on its own passage; a note close to none is left out."""
    anchored: list[AnchoredNote] = []
    for note in notes:
        passage = passages.anchor(note.wording, min_ratio)
        if passage is None:
            logger.warning("notes: no passage for note %r", note.wording)
            continue
        page = note.covers.strip().casefold() == NOTE_COVERS_PAGE
        section = None if page else passages.section(note.covers, passage)
        if section == ():
            logger.warning("notes: no section headed %r", note.covers)
        materials = tuple(kind_of(m) for m in note.materials)
        anchored.append(
            AnchoredNote(
                note.wording,
                passage,
                section,
                _reach(materials, note.wording),
                note.kind,
            )
        )
    return tuple(anchored)


def covering_notes(
    rule: RuleProposal, passage: Passage, notes: Iterable[AnchoredNote]
) -> tuple[AnchoredNote, ...]:
    """The notes covering the rule on its passage."""
    if not _takes_notes(rule):
        return ()
    return tuple(n for n in notes if n.covers(passage, rule.material))


def borrow_step(
    rule: RuleProposal,
    step: ProposedStep,
    covers: Iterable[Kind],
    unless: str | None = None,
) -> RuleProposal:
    """The rule with a step another page of its place states for a class it
    belongs to (D66); the rule itself when the step is not for it, or when
    one of its steps already says so or says the `unless` words.

    Only a curbside rule takes one: "empty all containers" is advice for the
    cart, and wrong for paint or motor oil taken to a drop-off.
    """
    reviewed = rule.state not in (
        RuleProposalState.PENDING,
        RuleProposalState.FAILED,
    )
    said = [s.words for s in rule.steps]
    wanted = set(words_of(unless or ""))
    if (
        reviewed
        or rule.disposition is not Disposition.CURBSIDE_RECYCLE
        or not _takes_notes(rule)
        or not any(belongs(kind_of(rule.material), c) for c in covers)
        or any(same_words(step.words, s) for s in said)
        or (wanted and any(wanted <= set(words_of(s)) for s in said))
    ):
        return rule
    return dataclasses.replace(rule, steps=(*rule.steps, step))


def _takes_notes(rule: RuleProposal) -> bool:
    """A rejected rule takes no notes: nothing is prepared for a bin that
    does not take it. Nor does an item attached to another: a note is about
    loose items."""
    attached = (rule.qualifier or "").casefold().startswith(_ATTACHED)
    return not attached and rule.accepted_status is not AcceptedStatus.REJECTED


def with_notes(
    rule: RuleProposal, covering: Iterable[AnchoredNote]
) -> RuleProposal:
    """The rule, its steps followed by each note covering it."""
    steps = list(rule.steps)
    quoted = {step.quote for step in steps}
    for note in covering:
        if note.passage.text not in quoted:
            steps.append(
                ProposedStep(note.wording, note.passage.text, note.kind)
            )
            quoted.add(note.passage.text)
    return dataclasses.replace(rule, steps=tuple(steps))
