"""The verification loop between extraction and the batch (D5, D21, D26).

Each rule is anchored to its source, then read by Jev; a rule Jev
rejects is extracted again, and after its third rejection it is kept,
flagged failed. Each alias is read once. The catch-all is anchored and
never sent to Jev. While Jev is unreachable the run waits and retries the
same proposal; the outage window and its 24-hour cap follow D41.
"""

import dataclasses
import logging
import re
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Final

from src.domain.exceptions import DomainError
from src.domain.ingestion.anchoring import (
    ANCHOR_MIN_RATIO,
    MAX_WINDOW_CHARS,
    WORDING_MIN_RATIO,
    Passage,
    SourcePassages,
)
from src.domain.ingestion.extraction_llm import (
    DISPOSITION_WORDS,
    Extraction,
    ExtractionError,
    StepKind,
)
from src.domain.ingestion.jev import (
    JEV_THRESHOLD,
    NO,
    YES,
    JevJudge,
    JevQuestion,
    JevRead,
    JevUnavailable,
)
from src.domain.ingestion.line_items import (
    bare_name,
    item_words,
    own_part,
    pairs_apart,
)
from src.domain.ingestion.notes import (
    AnchoredNote,
    anchor_notes,
    covering_notes,
    with_notes,
)
from src.domain.ingestion.proposals import (
    AliasProposal,
    AliasProposalState,
    BatchProposals,
    CatchAllProposal,
    ParentMaterialProposal,
    ProposedStep,
    RuleProposal,
    RuleProposalState,
)
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition
from src.domain.knowledge_base.taxonomy import kind_of, singular
from src.domain.knowledge_base.words import words_of

logger = logging.getLogger(__name__)

_WORD: Final = re.compile(r"[a-z0-9]{3,}")

MAX_JEV_FAILURES: Final = 3
# TODO: verify -- the backoff values are a plan choice, not measured.
FIRST_WAIT_S: Final = 2.0
MAX_WAIT_S: Final = 300.0
MAX_JEV_OUTAGE: Final = timedelta(hours=24)

_WORDS: Final = {d: word for word, d in DISPOSITION_WORDS.items()}


# How Jev is shown what a rule says beside its steps.
_LABELS: Final = {
    StepKind.ALLOWED: "May stay on the item",
    StepKind.LIMIT: "Not taken when",
}


def _yes_no(task: str, yes: str, no: str, guidance: str) -> JevQuestion:
    return JevQuestion(task=task, options={YES: yes, NO: no}, guidance=guidance)


_PASSAGE_ONLY: Final = (
    "Judge only by the passage and what is given about where it stands"
    + " (the source's title, the list it is on, the table row it sits in,"
    + " the notes), not by what you know of recycling elsewhere."
)

# D5: what Jev judges about a rule; never the container it goes in.
RULE_QUESTIONS: Final[Mapping[str, JevQuestion]] = {
    "same_meaning": _yes_no(
        "Is the rule's material, with its qualifier, the item the quote names?",
        "the same item, though it may be worded shorter",
        "another item, or a broader or narrower one than the quote names",
        _PASSAGE_ONLY
        + " Judge only which item it is; other questions cover the rest."
        + " Leaving out the quote's examples is not broader; leaving out"
        + " words that limit the item is. When the quote names several items"
        + " and the one this rule is about is given, compare the rule with"
        + " that item alone: the others have rules of their own. The"
        + " section the item is in can say what it is made of.",
    ),
    "accepted_status": _yes_no(
        "Does the passage support the rule's accepted status for the item?",
        "the passage supports exactly that status",
        "the passage gives another of the three statuses, or none",
        _PASSAGE_ONLY
        + " When the item is on a named list, that list gives its status"
        + " unless the quote itself says otherwise; lines near the quote may"
        + " belong to another list."
        + " Accepted: the program takes the item. Rejected: it does not"
        + " take or collect it. Conditional: it takes the item only when"
        + " something is true of it, or how it is collected is left open. A"
        + " table row whose collection ends 'or Other Means' is"
        + " conditional, so accepted is wrong for it; one collected"
        + " 'Curbside' or 'Curbside or Drop-off' is accepted. A step to"
        + " prepare the item does not make it conditional.",
    ),
    "disposition": _yes_no(
        "Does the passage support where the rule says the item goes?",
        "the passage supports that destination",
        "the passage names another destination, or none",
        _PASSAGE_ONLY
        + " Judge where the item goes, never the cart, bin or dumpster. An"
        + " item a recycling program's list accepts or collects, curbside"
        + " or otherwise, goes to recycling. A line telling people to throw"
        + " out what the program does not take sends its rejected items to"
        + " the trash, except an item dangerous to put there (a tank, a light"
        + " bulb): trash is wrong for it.",
    ),
    "steps_complete": _yes_no(
        "Does the rule list every step the quote tells people to take with"
        + " this item?",
        "the quote tells them to take no step with it, or the rule lists each"
        + " one",
        "the quote tells people to do something to this item, and the rule"
        + " leaves it out",
        "Judge only by the quote. A step is something people do to the item"
        + " before setting it out, such as removing a part or flattening it."
        + " An instruction written beside one item on a line is for that item"
        + " alone. How the item is collected, what it is made of, and"
        + " examples of it are not steps.",
    ),
    "steps_supported": _yes_no(
        "Is each step the rule lists given for this item by the quote or a"
        + " note?",
        "each listed step is given for it, or the rule lists no step",
        "a listed step is given nowhere, or is given for another item",
        _PASSAGE_ONLY
        + " An instruction written beside one item on a line is for that item"
        + " alone. A note covers every item the list or page holds unless it"
        + " names the ones it is for.",
    ),
}


def rule_questions(rule: RuleProposal) -> Mapping[str, JevQuestion]:
    """The questions that fit the rule: no passage can support the unknown
    destination of a rejected item. An accepted item goes somewhere, so an
    unknown one is still asked about, and fails. A rule with no steps has
    none to support."""
    unfit: set[str] = set()
    if (
        rule.disposition is Disposition.UNKNOWN
        and rule.accepted_status is AcceptedStatus.REJECTED
    ):
        unfit.add("disposition")
    if not any(step.kind is StepKind.PREPARE for step in rule.steps):
        unfit.add("steps_supported")
    return {
        name: question
        for name, question in RULE_QUESTIONS.items()
        if name not in unfit
    }


# D26: what Jev judges about an alias.
ALIAS_QUESTIONS: Final[Mapping[str, JevQuestion]] = {
    "names_material": _yes_no(
        "Is a thing people call by the alias an item of this material?",
        "it is another name for the material, or one kind or example of it",
        "it is made of something else, or is another sort of item",
        "People search by the name of the thing in their hand, so the alias"
        + " is often narrower than the material and need not name what it is"
        + " made of: a 'soda can' is an item of 'aluminum can'. The reason is"
        + " a model's claim; do not take it as proof.",
    ),
    "means_this_material": _yes_no(
        "Would someone searching the alias mean this material rather than"
        + " one of its siblings?",
        "the alias means this material and no sibling",
        "the alias could as well mean a sibling",
        "Weigh the material only against the siblings listed; with none"
        + " listed, the alias cannot mean one. A soup can may be steel or"
        + " aluminum, so 'soup can' does not mean 'steel can' where 'aluminum"
        + " can' is a sibling, but it does mean 'metal can', which covers"
        + " both.",
    ),
}


class CorrectionNotAnchoredError(DomainError):
    """The owner's corrected rule is close to no passage of its source."""


class JevOutageError(DomainError):
    """Jev stayed unreachable for MAX_JEV_OUTAGE; the run fails (D41)."""


def _rule_text(rule: RuleProposal) -> str:
    qualified = f" ({rule.qualifier})" if rule.qualifier else ""
    said = {
        kind: "; ".join(s.stated_support for s in rule.steps if s.kind is kind)
        for kind in StepKind
    }
    return "\n".join(
        [
            f"Material: {rule.material}{qualified}",
            f"Accepted status: {rule.accepted_status}",
            f"Goes to: {_WORDS[rule.disposition]}",
            f"Preparation steps: {said[StepKind.PREPARE] or 'none'}",
            *(f"{label}: {said[k]}" for k, label in _LABELS.items() if said[k]),
            f"Support: {rule.stated_support}",
        ]
    )


def _siblings(
    alias: AliasProposal, parents: Iterable[ParentMaterialProposal]
) -> list[str]:
    return sorted(
        {
            child
            for parent in parents
            if alias.material in parent.children
            for child in parent.children
            if child != alias.material
        }
    )


def _alias_state(
    alias: AliasProposal, parents: Iterable[ParentMaterialProposal]
) -> dict[str, str]:
    return {
        "alias": alias.alias,
        "material": alias.material,
        "reason": alias.reason,
        "siblings": ", ".join(_siblings(alias, parents)) or "none",
    }


def _with_read(
    alias: AliasProposal, read: JevRead, threshold: float
) -> AliasProposal:
    """D27: an alias Jev rejects stays in the batch, marked rejected."""
    return dataclasses.replace(
        alias,
        jev_read=read,
        state=(
            AliasProposalState.JEV_REJECTED
            if read.rejects(threshold)
            else AliasProposalState.PENDING
        ),
    )


def read_alias(
    judge: JevJudge, alias: AliasProposal, *, threshold: float = JEV_THRESHOLD
) -> AliasProposal:
    """The alias with Jev's read of D26's two questions, asked once.

    For an alias proposed outside a run: Jev is not waited on, so
    JevUnavailable reaches the caller.
    """
    answers = judge.ask(_alias_state(alias, ()), ALIAS_QUESTIONS)
    read = JevRead(model=judge.model, answers=dict(answers))
    return _with_read(alias, read, threshold)


def _same_rule(a: RuleProposal, b: RuleProposal) -> bool:
    def key(rule: RuleProposal) -> tuple[str, str]:
        return rule.material.casefold(), (rule.qualifier or "").casefold()

    return key(a) == key(b)


def _says_the_same(a: RuleProposal, b: RuleProposal) -> bool:
    return (
        _same_rule(a, b)
        and a.accepted_status is b.accepted_status
        and a.disposition is b.disposition
        and a.effective_from == b.effective_from
    )


def _rule_passage(
    passages: SourcePassages, rule: RuleProposal, min_ratio: float
) -> Passage | None:
    """D51: the line the rule's source wording is, when it is on the page;
    else the passage its stated support rewords."""
    wording = passages.best(rule.source_wording)
    if wording is not None and wording.ratio >= WORDING_MIN_RATIO:
        return wording.passage
    support = passages.anchor(rule.stated_support, min_ratio)
    if support is None or not _names_material(support.text, rule.material):
        return None
    return support


def _words(text: str) -> set[str]:
    found: list[str] = _WORD.findall(text.casefold())
    return {singular(word) for word in found}


def _names_material(text: str, material: str) -> bool:
    """A paraphrase close to a header or a stock phrase ("do not put it in
    the recycling") is close to no line about the item: the passage must
    name a word of the material."""
    return not _words(material).isdisjoint(_words(text))


def _anchored_steps(
    passages: SourcePassages,
    steps: Iterable[ProposedStep],
    own: Passage,
    min_ratio: float,
    covering: Sequence[AnchoredNote] | None = None,
) -> tuple[ProposedStep, ...]:
    """Each step with the passage it comes from; steps the model split out
    of one passage ("flatten and cut") are one step again.

    With `covering`, a step comes from the item's own line or one of those
    notes, or has no quote; one quoted already keeps its quote, as a
    repeat's step has it from the repeat's line.
    """
    quoted: dict[str, ProposedStep] = {}
    for n, step in enumerate(steps):
        said = step.stated_support
        if step.source_url is not None:
            # Quoted from another page, so this one cannot anchor it (D66).
            quoted[step.quote or said] = step
            continue
        if covering is None:
            quote = passages.step_quote(said, own, min_ratio)
        elif step.quote is not None:
            quote = step.quote
        else:
            quote = passages.line_quote(said, own, min_ratio) or next(
                (
                    note.passage.text
                    for note in covering
                    if passages.quote_within(said, note.passage, min_ratio)
                ),
                None,
            )
        key = quote if quote is not None else f"unquoted {n}"
        before = quoted.get(key)
        support = said if before is None else f"{before.stated_support}; {said}"
        quoted[key] = dataclasses.replace(
            step, stated_support=support, quote=quote
        )
    return tuple(quoted.values())


def anchor_rule(
    passages: SourcePassages,
    rule: RuleProposal,
    min_ratio: float = ANCHOR_MIN_RATIO,
    *,
    notes: Sequence[AnchoredNote] | None = None,
) -> tuple[RuleProposal, Passage] | None:
    """The rule quoted from its passage, steps too, and given the notes
    covering it (D52); or None if invented.

    With `notes`, a step from neither the rule's line nor a note covering
    it has no quote, so Jev sees nothing that supports it (D61): shown
    "flatten and cut" as a note, he takes it for the can's own. Without,
    as for the owner's corrected rule, a step may come from any line.
    """
    passage = _rule_passage(passages, rule, min_ratio)
    if passage is None:
        return None
    passage = passages.without_class(passage)
    covering = None if notes is None else covering_notes(rule, passage, notes)
    steps = _anchored_steps(passages, rule.steps, passage, min_ratio, covering)
    anchored = dataclasses.replace(rule, quote=passage.text, steps=steps)
    return with_notes(anchored, covering or ()), passage


def _quotes(
    passages: SourcePassages, rules: Iterable[RuleProposal]
) -> dict[uuid.UUID, str]:
    """The line each rule quotes, by the rule's id; none if invented."""
    return {
        rule.id: passages.without_class(found).text
        for rule in rules
        if (found := _rule_passage(passages, rule, ANCHOR_MIN_RATIO))
        is not None
    }


def line_items(
    rules: Iterable[RuleProposal], quotes: Mapping[uuid.UUID, str]
) -> dict[str, tuple[str, ...]]:
    """The materials with a rule on each quoted line, by its quote."""
    items: dict[str, dict[str, None]] = {}
    for rule in rules:
        if (quote := quotes.get(rule.id)) is not None:
            items.setdefault(quote, {})[rule.material] = None
    return {quote: tuple(materials) for quote, materials in items.items()}


def _with_steps_of(
    passages: SourcePassages, rule: RuleProposal, other: RuleProposal
) -> RuleProposal:
    """The rule with the other's steps too, each quoted from the other's
    line while that line is known."""
    if other.state is RuleProposalState.FAILED:
        return rule
    own = _rule_passage(passages, other, ANCHOR_MIN_RATIO)
    theirs = (
        other.steps
        if own is None
        else _anchored_steps(passages, other.steps, own, ANCHOR_MIN_RATIO, ())
    )
    sourced = {s.stated_support: s for s in theirs if s.quote is not None}
    mine = tuple(
        sourced.get(s.stated_support, s) if s.quote is None else s
        for s in rule.steps
    )
    said = {s.stated_support for s in mine}
    quoted = {s.quote for s in mine if s.quote is not None}
    more = tuple(
        s
        for s in theirs
        if s.stated_support not in said and s.quote not in quoted
    )
    return dataclasses.replace(rule, steps=(*mine, *more))


def without_repeats(
    passages: SourcePassages, rules: Sequence[RuleProposal]
) -> tuple[RuleProposal, ...]:
    """The rules, less each that says again what another does (D58).

    A general line's examples ("containers, like bottles and cups") are
    often listed by themselves too ("Plastic cups"); two current rules on
    one item cannot be approved (INV-DATA-002). The line naming the fewest
    items is kept, with the steps of both, and one Jev failed gives way
    whole. Rules that differ on status, destination or date are both kept:
    the owner settles those.
    """
    quotes = _quotes(passages, rules)
    items = line_items(rules, quotes)

    def rank(rule: RuleProposal) -> tuple[bool, int]:
        named = items.get(quotes.get(rule.id, ""), ())
        return rule.state is RuleProposalState.FAILED, len(named)

    kept: list[RuleProposal] = []
    for rule in rules:
        again = next((k for k in kept if _says_the_same(k, rule)), None)
        if again is None or rule.id not in quotes or again.id not in quotes:
            kept.append(rule)
            continue
        better, other = sorted((again, rule), key=rank)
        kept[kept.index(again)] = _with_steps_of(passages, better, other)
        logger.info("verification: repeated rule material=%r", rule.material)
    return tuple(kept)


def with_own_quotes(
    rules: Iterable[RuleProposal], items: Mapping[str, Sequence[str]]
) -> tuple[RuleProposal, ...]:
    """Each rule quoted by its own part of a line that lists several items,
    so an answer on eggshells does not cite the whole list (D68). `items`
    holds the materials of each line, by its quote."""

    def own(rule: RuleProposal) -> str | None:
        line = rule.quote or ""
        return own_part(line, rule.material, items.get(line, ())) or rule.quote

    return tuple(dataclasses.replace(r, quote=own(r)) for r in rules)


def line_aliases(
    rules: Sequence[RuleProposal], proposed: Sequence[AliasProposal]
) -> tuple[AliasProposal, ...]:
    """An alias for each material its line names without what it is made
    of (D62), for the owner to approve. None for a name the
    model proposed, or that fits two of the batch's materials."""
    taken = {tuple(_names(a.alias)) for a in proposed}
    names = {r.material for r in rules}
    found: dict[str, AliasProposal] = {}
    for rule in rules:
        name = bare_name(rule.quote or "", rule.material)
        if name is None or tuple(_names(name)) in taken:
            continue
        if any(m != rule.material and kind_of(m).form == name for m in names):
            continue
        reason = f'The line on the page calls this item "{name}".'
        _ = found.setdefault(
            rule.material, AliasProposal(rule.material, name, reason)
        )
    return tuple(found.values())


def _names(text: str) -> list[str]:
    return [singular(w) for w in words_of(text)]


def rule_state(
    passages: SourcePassages,
    passage: Passage,
    rule: RuleProposal,
    *,
    source_title: str | None = None,
    materials: Sequence[str] = (),
) -> dict[str, str]:
    """Jev's state: the passage window, where it stands on the page, the
    quote, notes, the model's rule.

    D13: never the whole page. Notes are the steps' own passages, so Jev
    can judge a note copied from elsewhere on the page (AC-48).
    `materials` are those of every rule on the quoted line (D55); its pairs
    are split in the window and quote, never in the rule's own quote (D71).
    """
    notes = [step.quote for step in rule.steps if step.quote is not None]
    line = pairs_apart(passage.text, materials)
    window = passages.window(passage).replace(passage.text, line)
    state = {"passage": window, "quote": line}
    table = passages.table_row(passage) or passages.table_title(passage)
    if source_title:
        state["source"] = source_title[:MAX_WINDOW_CHARS]
    if table is not None:
        state["table"] = table
    elif (name := passages.list_name(passage)) is not None:
        state["list"] = f"The quoted item is on this list: {name}."
    if (
        rule.accepted_status is AcceptedStatus.REJECTED
        and rule.disposition is Disposition.LANDFILL
        and (refused := passages.throw_out_line()) is not None
    ):
        state["not_taken"] = refused
    if len(materials) > 1:
        words = item_words(line, rule.material, materials)
        called = f'the one it calls "{words}"' if words else "one of them"
        state["item"] = (
            "The quote names several items, each with a rule of its own."
            + f" This rule is only about {called}."
        )
    if notes:
        state["notes"] = "\n".join(dict.fromkeys(notes))
    state["rule"] = _rule_text(rule)
    return state


def verify_correction(
    judge: JevJudge,
    source_text: str,
    rule: RuleProposal,
    *,
    source_title: str | None = None,
    quoted: Iterable[tuple[str, str]] = (),
    threshold: float = JEV_THRESHOLD,
    anchor_min_ratio: float = ANCHOR_MIN_RATIO,
) -> RuleProposal:
    """The owner's corrected rule, anchored and read once by Jev (D22).

    `quoted` holds the material and quote of each live rule of the page, so
    Jev is told of the other items on the corrected rule's line (D55).

    Unlike a run, a rule Jev rejects is not extracted again and Jev is
    not waited on: the owner reads Jev's read before approving, so a
    rejected rule is only flagged failed. Raises
    CorrectionNotAnchoredError, or JevUnavailable when Jev does not
    answer.
    """
    passages = SourcePassages(source_text)
    anchored = anchor_rule(passages, rule, anchor_min_ratio)
    if anchored is None:
        raise CorrectionNotAnchoredError(
            f"no passage of the source is close to {rule.stated_support!r}"
        )
    rule, passage = anchored
    near = {m: quote for m, quote in quoted if quote in passage.text}
    near[rule.material] = passage.text
    on_line = [
        m
        for m, quote in near.items()
        if quote in (passage.text, own_part(passage.text, m, tuple(near)))
    ]
    state = rule_state(
        passages,
        passage,
        rule,
        source_title=source_title,
        materials=on_line,
    )
    answers = judge.ask(state, rule_questions(rule))
    read = JevRead(model=judge.model, answers=dict(answers))
    if not read.rejects(threshold):
        return dataclasses.replace(rule, jev_read=read)
    return dataclasses.replace(
        rule,
        jev_read=read,
        jev_failures=1,
        state=RuleProposalState.FAILED,
    )


class VerificationLoop:
    _judge: JevJudge
    _sleep: Callable[[float], None]
    _clock: Callable[[], datetime]
    _threshold: float
    _anchor_min_ratio: float
    _outage_since: datetime | None

    def __init__(
        self,
        *,
        judge: JevJudge,
        sleep: Callable[[float], None],
        clock: Callable[[], datetime],
        threshold: float = JEV_THRESHOLD,
        anchor_min_ratio: float = ANCHOR_MIN_RATIO,
    ) -> None:
        self._judge = judge
        self._sleep = sleep
        self._clock = clock
        self._threshold = threshold
        self._anchor_min_ratio = anchor_min_ratio
        self._outage_since = None

    def run(
        self,
        extraction: Extraction,
        source_text: str,
        *,
        source_title: str | None = None,
        reextract: Callable[[], Extraction],
        on_wait: Callable[[], None],
        on_resume: Callable[[], None],
    ) -> BatchProposals:
        """Raises JevOutageError, or JevUnavailable when it will not clear.

        `on_wait` runs before the run first sleeps on a proposal (TR-08);
        `on_resume` once Jev answers it. When the model cannot extract
        again, the rules Jev turned down fail and the rest are kept.
        """
        self._outage_since = None
        proposed = BatchProposals.from_extraction(extraction)
        passages = SourcePassages(source_text)
        notes = anchor_notes(passages, extraction.notes, self._anchor_min_ratio)
        # Read before repeats go: what is left on a line of several items is
        # still one of several.
        items = line_items(proposed.rules, _quotes(passages, proposed.rules))
        proposed = dataclasses.replace(
            proposed, rules=without_repeats(passages, proposed.rules)
        )
        order = {rule.id: n for n, rule in enumerate(proposed.rules)}
        kept: list[RuleProposal] = []
        dropped: list[RuleProposal] = []
        queue = list(proposed.rules)
        while queue:
            rejected: list[RuleProposal] = []
            for rule in queue:
                anchored = anchor_rule(
                    passages, rule, self._anchor_min_ratio, notes=notes
                )
                if anchored is None:
                    dropped.append(
                        dataclasses.replace(
                            rule, quote=None, state=RuleProposalState.DROPPED
                        )
                    )
                    continue
                rule, passage = anchored
                state = rule_state(
                    passages,
                    passage,
                    rule,
                    source_title=source_title,
                    materials=items.get(passage.text, ()),
                )
                read = self._ask(
                    state, rule_questions(rule), on_wait, on_resume
                )
                judged = dataclasses.replace(rule, jev_read=read)
                if not read.rejects(self._threshold):
                    kept.append(judged)
                    continue
                judged = dataclasses.replace(
                    judged, jev_failures=judged.jev_failures + 1
                )
                if judged.jev_failures >= MAX_JEV_FAILURES:
                    logger.info(
                        "verification: rule failed material=%r",
                        judged.material,
                    )
                    kept.append(
                        dataclasses.replace(
                            judged, state=RuleProposalState.FAILED
                        )
                    )
                else:
                    rejected.append(judged)
            try:
                queue = self._extracted_again(passages, rejected, reextract)
            except ExtractionError as exc:
                logger.warning(
                    "verification: could not extract again, failing"
                    + " rules=%d: %s",
                    len(rejected),
                    exc,
                )
                kept.extend(
                    dataclasses.replace(rule, state=RuleProposalState.FAILED)
                    for rule in rejected
                )
                queue = []

        aliases = tuple(
            self._read_alias(alias, proposed.parents, on_wait, on_resume)
            for alias in proposed.aliases
        )
        # The page's own word: Jev's read is for the owner to see, and his
        # doubt does not hold it back (D64).
        named = tuple(
            dataclasses.replace(
                self._read_alias(alias, proposed.parents, on_wait, on_resume),
                state=AliasProposalState.PENDING,
            )
            for alias in line_aliases(kept, proposed.aliases)
        )
        return dataclasses.replace(
            proposed,
            # Last, so Jev and the checks above read the whole line.
            rules=with_own_quotes(
                without_repeats(
                    passages, sorted(kept, key=lambda r: order[r.id])
                ),
                items,
            ),
            dropped=tuple(sorted(dropped, key=lambda r: order[r.id])),
            aliases=(*aliases, *named),
            catch_alls=tuple(
                self._anchor_catch_all(passages, c) for c in proposed.catch_alls
            ),
        )

    def _anchor_catch_all(
        self, passages: SourcePassages, catch_all: CatchAllProposal
    ) -> CatchAllProposal:
        passage = passages.anchor(
            catch_all.stated_support, self._anchor_min_ratio
        )
        quote = None if passage is None else passage.text
        return dataclasses.replace(catch_all, quote=quote)

    def _extracted_again(
        self,
        passages: SourcePassages,
        rejected: list[RuleProposal],
        reextract: Callable[[], Extraction],
    ) -> list[RuleProposal]:
        """Each rejected rule's new version, or the rule itself if absent."""
        if not rejected:
            return []
        fresh = list(
            without_repeats(
                passages, BatchProposals.from_extraction(reextract()).rules
            )
        )
        again: list[RuleProposal] = []
        for rule in rejected:
            match = next((f for f in fresh if _same_rule(f, rule)), None)
            if match is None:
                again.append(rule)
                continue
            fresh.remove(match)
            again.append(
                dataclasses.replace(
                    match, id=rule.id, jev_failures=rule.jev_failures
                )
            )
        logger.info(
            "verification: extracted again rules=%d found=%d",
            len(rejected),
            sum(a is not r for a, r in zip(again, rejected, strict=True)),
        )
        return again

    def _read_alias(
        self,
        alias: AliasProposal,
        parents: Iterable[ParentMaterialProposal],
        on_wait: Callable[[], None],
        on_resume: Callable[[], None],
    ) -> AliasProposal:
        state = _alias_state(alias, parents)
        read = self._ask(state, ALIAS_QUESTIONS, on_wait, on_resume)
        return _with_read(alias, read, self._threshold)

    def _ask(
        self,
        state: Mapping[str, str],
        questions: Mapping[str, JevQuestion],
        on_wait: Callable[[], None],
        on_resume: Callable[[], None],
    ) -> JevRead:
        """Jev's read, waiting out a temporary outage for up to a day."""
        waited = False
        delay = FIRST_WAIT_S
        while True:
            try:
                answers = self._judge.ask(state, questions)
            except JevUnavailable as exc:
                if not exc.transient:
                    logger.error("verification: Jev refused: %s", exc)
                    raise
                self._check_outage(exc)
                if not waited:
                    waited = True
                    on_wait()
                logger.warning(
                    "verification: Jev unreachable, retrying in %gs: %s",
                    delay,
                    exc,
                )
                self._sleep(delay)
                delay = min(delay * 2, MAX_WAIT_S)
                continue
            if waited:
                on_resume()
            else:
                self._outage_since = None
            return JevRead(model=self._judge.model, answers=dict(answers))

    def _check_outage(self, exc: JevUnavailable) -> None:
        """Start the outage, or raise JevOutageError once it is a day old."""
        now = self._clock()
        if self._outage_since is None:
            self._outage_since = now
        elif now - self._outage_since >= MAX_JEV_OUTAGE:
            since = self._outage_since.isoformat()
            logger.error(
                "verification: Jev unreachable since %s; failing", since
            )
            raise JevOutageError(
                f"Jev has been unreachable since {since}: {exc}"
            ) from exc
