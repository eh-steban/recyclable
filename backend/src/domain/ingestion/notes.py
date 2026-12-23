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
from src.domain.ingestion.proposals import ProposedStep, RuleProposal
from src.domain.knowledge_base.rule import AcceptedStatus
from src.domain.knowledge_base.taxonomy import (
    Kind,
    belongs,
    classes_named,
    kind_of,
)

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
    """The notes covering the rule on its passage. A rejected rule takes
    none: nothing is prepared for a bin that does not take it. Nor does an
    item attached to another: the size limit is about loose items."""
    attached = (rule.qualifier or "").casefold().startswith(_ATTACHED)
    if attached or rule.accepted_status is AcceptedStatus.REJECTED:
        return ()
    return tuple(n for n in notes if n.covers(passage, rule.material))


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
