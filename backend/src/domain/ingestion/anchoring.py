"""Anchoring: the source passage closest to a model's stated support (D21).

The model words its support in its own words; anchoring finds the real
passage it rewords, and that passage, cut from the source as read, is
the quote (TR-07). A support close to no passage is likely invented.

The source's lines are the extraction prompt's lines: a sentence, a
semicolon item, or the part on either side of a colon. A comma-list item
and a parenthetical are passages of their own, and a run of up to three
lines is one passage, for a table row read a cell to a line (an HTML
table, or a PDF table drawn without rules).
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Final

from src.domain.quote_normalize import normalize

# TODO: verify -- Task 3.5 sets it from the eval run's calibration.
ANCHOR_MIN_RATIO: Final = 0.6
# A rule's source wording this close to a passage is on the page (D51).
WORDING_MIN_RATIO: Final = 0.9
MAX_RUN_LINES: Final = 3
# A window over this many characters keeps to the neighbouring lines of
# the prompt's sense, and is cut to this length where those run long, so
# Jev never reads a page set as one long line (D13). No longer passage is
# a quote.
MAX_WINDOW_CHARS: Final = 2000

# A sentence ends at a stop before a space, the end, or a capital: a
# reader may join "recycling.That" across a dropped tag.
# A closing quotation mark after the stop belongs to the sentence.
_CLAUSE_END: Final = re.compile(
    r"\n|;|:(?=\s)|[.!?][\"\u201d\u2019']?(?=\s|$|[A-Z])"
)
_KEEPS_END: Final = frozenset(".!?")
_TRIM: Final = " \t\r\n.;:,"


@dataclass(frozen=True, slots=True)
class Passage:
    """A span of the source text: `text` is `source[start:end]`."""

    start: int
    end: int
    text: str


@dataclass(frozen=True, slots=True)
class Anchor:
    passage: Passage
    ratio: float


def _key(text: str) -> str:
    return normalize(text).casefold()


def _span(text: str, start: int, end: int, trim: str) -> Passage | None:
    while start < end and text[start] in trim:
        start += 1
    while end > start and text[end - 1] in trim:
        end -= 1
    if start == end:
        return None
    return Passage(start, end, text[start:end])


def _clauses(text: str) -> list[Passage]:
    clauses: list[Passage] = []
    start = 0
    for match in _CLAUSE_END.finditer(text):
        end = match.end() if match.group()[0] in _KEEPS_END else match.start()
        clause = _span(text, start, end, " \t\r\n,")
        if clause is not None:
            clauses.append(clause)
        start = match.end()
    last = _span(text, start, len(text), " \t\r\n,")
    if last is not None:
        clauses.append(last)
    return clauses


def _pieces(text: str, clause: Passage) -> list[Passage]:
    """The clause's comma items, if it has several, and parentheticals."""
    items: list[Passage] = []
    inner: list[Passage] = []
    depth = 0
    item_start = clause.start
    open_at = clause.start
    for at in range(clause.start, clause.end):
        char = text[at]
        if char == "(":
            if depth == 0:
                open_at = at + 1
            depth += 1
        elif char == ")" and depth > 0:
            depth -= 1
            if depth == 0:
                inner.append(Passage(open_at, at, text[open_at:at]))
        elif char == "," and depth == 0:
            items.append(Passage(item_start, at, ""))
            item_start = at + 1
    pieces = [Passage(item_start, clause.end, "")] if items else []
    spans = [*items, *pieces, *inner]
    found = [_span(text, p.start, p.end, _TRIM) for p in spans]
    return [p for p in found if p is not None]


def _lines(text: str) -> list[Passage]:
    lines: list[Passage] = []
    start = 0
    for line in text.split("\n"):
        found = _span(text, start, start + len(line), " \t\r")
        if found is not None:
            lines.append(found)
        start += len(line) + 1
    return lines


def _list_name(line: Passage) -> str:
    return _key(line.text).strip(_TRIM)


_TABLE_TITLE: Final = re.compile(r"^Table \d+:.*$", re.MULTILINE)
# A table's title may wrap once; more lines before cells is not a header.
MAX_TITLE_LINES: Final = 2
# A page break's header and footer lines between two rows of one table.
MAX_BREAK_LINES: Final = 3

CLASS_HEADING: Final = "material class"

# A line that is only the name of a list of items.
_LIST_NAMES: Final = frozenset({"accepted", "not accepted"})
# A line that announces a list in words of its own, as flyers do: "Compost
# these items", "NO!".
_ANNOUNCES: Final = re.compile(
    r"^(?:no|yes)!$|^(?:please )?(?:do not |don't |never )?"
    + r"(?:accept|bring|compost|place|put|recycle|take|throw)\b.*"
    + r"\b(?:these|the following)\b(?: items| materials)?"
    + r"(?:\W*$| (?:at|in|on)\b)"
)
# A short line that may open a list of the opposite kind, in words the page
# made up ("Not allowed", "Keep these out"), so the list above it ends there.
_REFUSES: Final = re.compile(
    r"\b(?:avoid|don't|don’t|except|keep|never|no|non|not|nope|out|without)\b"
)
_MAX_HEADING_WORDS: Final = 6
# A limit on size or number refuses nothing ("4 feet maximum, no larger than").
_LIMITS: Final = re.compile(r"\bno \w+ than\b")


def _only(words: str) -> re.Pattern[str]:
    """Matches a line that says these words, over and over, and no others."""
    return re.compile(rf"\W*(?:{words})(?:\W+(?:{words}))*\W*")


# What is printed on the cart beside the announcement: its name, and "NO TRASH".
_CART: Final = _only("compost|composta|organics|recycle|recycling|reciclaje")
_NO_TRASH: Final = _only("no (?:trash|garbage|basura)")
# A line that is only where refused things go heads a list of them.
_DISPOSAL: Final = _only(
    "(?:landfill|trash|garbage|basura)(?: (?:bin|can|cart|container|only))?"
)
# How far below its announcement an item may be: a flyer's drawings leave
# stray words between the two.
MAX_ANNOUNCED_LINES: Final = 30
# What may follow a heading on the line it leads ("Metals. Accepted").
_LEADS: Final = re.compile(r"[.:,;]|\W+(?:not )?accepted\b")
# A line further below a list's name than this is not taken as its item.
MAX_LIST_LINES: Final = 20
# A section's heading is a short line that is no sentence.
MAX_HEADING_CHARS: Final = 60
_SENTENCE_ENDS: Final = (".", "!", ";", ",")
_THROW_OUT: Final = re.compile(
    r"\bwhen in doubt,? throw (?:it|them) (?:out|away)\b", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class _Section:
    """The lines from `start` to before `end`, as indexes into the page's
    lines; `headed` when the first of them is the section's heading."""

    start: int
    end: int
    headed: bool


@dataclass(frozen=True, slots=True)
class _Row:
    """A table row: where it starts, its table's title, and its cells."""

    start: int
    title: str
    headings: list[str]
    cells: list[str]


def _longest_gap(lines: list[str]) -> int:
    """The most lines in a row without cells."""
    longest = run = 0
    for line in lines:
        run = 0 if "\t" in line else run + 1
        longest = max(longest, run)
    return longest


def _announces(line: Passage) -> bool:
    return _ANNOUNCES.match(_key(line.text)) is not None


def _may_refuse(line: Passage) -> bool:
    key = _key(line.text)
    # A flyer says a line again in a second language after a bar.
    said = [_LIMITS.sub("", part) for part in key.split(" | ")]
    return _DISPOSAL.fullmatch(key) is not None or any(
        len(words.split()) <= _MAX_HEADING_WORDS
        and _REFUSES.search(words) is not None
        for words in said
    )


def _inside(passage: Passage, other: Passage) -> bool:
    return other.start <= passage.start and passage.end <= other.end


class SourcePassages:
    """Every passage of one source, ready to score supports against."""

    _text: str
    _clauses: list[Passage]
    _lines: list[Passage]
    _candidates: list[tuple[Passage, str]]
    _sections: list[_Section]

    def __init__(self, source_text: str) -> None:
        self._text = source_text
        self._clauses = _clauses(source_text)
        self._lines = _lines(source_text)
        self._sections = self._find_sections()
        runs = [
            Passage(
                first.start,
                last.end,
                source_text[first.start : last.end],
            )
            for size in range(2, MAX_RUN_LINES + 1)
            for first, last in zip(
                self._clauses, self._clauses[size - 1 :], strict=False
            )
        ]
        pieces = [
            piece
            for clause in self._clauses
            for piece in _pieces(source_text, clause)
        ]
        self._candidates = [
            (passage, _key(passage.text))
            for passage in (*self._clauses, *pieces, *runs)
            if len(passage.text) <= MAX_WINDOW_CHARS
        ]

    def best(self, support: str) -> Anchor | None:
        """The closest passage and its similarity, however low."""
        return self._closest(support, self._candidates)

    def _closest(
        self, support: str, candidates: Iterable[tuple[Passage, str]]
    ) -> Anchor | None:
        matcher = SequenceMatcher(None, autojunk=False)
        matcher.set_seq2(_key(support))
        best: Anchor | None = None
        for passage, key in candidates:
            matcher.set_seq1(key)
            floor = -1.0 if best is None else best.ratio
            if matcher.real_quick_ratio() <= floor:
                continue
            if matcher.quick_ratio() <= floor:
                continue
            ratio = matcher.ratio()
            if ratio > floor:
                best = Anchor(passage, ratio)
        return best

    def anchor(
        self, support: str, min_ratio: float = ANCHOR_MIN_RATIO
    ) -> Passage | None:
        """The passage the support rewords, or None if none is close."""
        found = self.best(support)
        if found is None or found.ratio < min_ratio:
            return None
        return found.passage

    def step_quote(
        self, step: str, own: Passage, min_ratio: float = ANCHOR_MIN_RATIO
    ) -> str | None:
        """The passage a rule's step comes from: the rule's own passage
        first, then the rest of the page.

        A short step is close to many short lines ("recycle the clean
        part" to a menu's "Recycle & Compost"), so away from the rule's own
        passage it must be on the page nearly word for word.
        """
        return self._step_quote(step, own, self._candidates, min_ratio)

    def line_quote(
        self, step: str, own: Passage, min_ratio: float = ANCHOR_MIN_RATIO
    ) -> str | None:
        """As `step_quote`, but only from the lines the rule's passage is
        on: a sentence that goes on about the item, not another item's
        line."""
        lines = [
            line
            for line in self._lines
            if line.start < own.end and own.start < line.end
        ]
        near = [
            (passage, key)
            for passage, key in self._candidates
            if any(_inside(passage, line) for line in lines)
        ]
        return self._step_quote(step, own, near, min_ratio)

    def quote_within(
        self, step: str, own: Passage, min_ratio: float = ANCHOR_MIN_RATIO
    ) -> str | None:
        """The part of the passage the step comes from."""
        return self._step_quote(step, own, (), min_ratio)

    def _step_quote(
        self,
        step: str,
        own: Passage,
        around: Sequence[tuple[Passage, str]],
        min_ratio: float,
    ) -> str | None:
        within = [c for c in self._candidates if _inside(c[0], own)]
        held = self._holding(step, within)
        if held is not None:
            return held.text
        for candidates, floor in (
            (around, WORDING_MIN_RATIO),
            (within, min_ratio),
        ):
            found = self._closest(step, candidates)
            if found is not None and found.ratio >= floor:
                return found.passage.text
        return None

    def _holding(
        self, step: str, candidates: Iterable[tuple[Passage, str]]
    ) -> Passage | None:
        """The shortest passage with the step's words in it, unbroken."""
        key = _key(step).strip(_TRIM)
        if " " not in key:
            return None
        words = re.compile(rf"(?<!\w){re.escape(key)}(?!\w)")
        holding = [p for p, text in candidates if words.search(text)]
        return min(holding, key=lambda p: p.end - p.start, default=None)

    def _find_sections(self) -> list[_Section]:
        """The sections set over several lines.

        Two shapes start one: the first named list of a section
        ("Metals", "Accepted", ...), under its heading if the line above
        reads as one; and a question, which leads its answer. A list's name
        starts the next section when it comes round again, or is the one
        the page's first section opens with. A section holding only the
        page's second list cannot be told from the end of the one before.
        """
        starts: dict[int, bool] = {}
        questions: list[int] = []
        seen: set[str] = set()
        first = ""
        for i, line in enumerate(self._lines):
            name = _list_name(line)
            if name in _LIST_NAMES:
                first = first or name
                if name == first or name in seen:
                    seen = set()
                    headed = i > 0 and self._is_heading(self._lines[i - 1])
                    starts |= dict.fromkeys(questions, True)
                    starts[i - 1 if headed else i] = headed
                # A question between two lists of one section is part of it.
                questions = []
                seen.add(name)
            elif line.text.endswith("?"):
                questions.append(i)
        starts |= dict.fromkeys(questions, True)
        ordered = sorted(starts)
        ends = [*ordered[1:], len(self._lines)]
        return [
            _Section(start, end, starts[start])
            for start, end in zip(ordered, ends, strict=False)
        ]

    def _is_heading(self, line: Passage) -> bool:
        return (
            len(line.text) <= MAX_HEADING_CHARS
            and not line.text.endswith(_SENTENCE_ENDS)
            and _list_name(line) not in _LIST_NAMES
        )

    def section(
        self, heading: str, note: Passage | None = None
    ) -> tuple[Passage, ...]:
        """The lines a note's heading leads.

        A reader may set a whole section on one line led by its heading
        ("Metals. Not Accepted: Scrap metal; ..."), so "Metals" is the
        lines of both "Metals. Accepted" and "Metals. Not Accepted"; or
        set the heading on a line of its own, above the section's lines.
        A heading naming only a list many sections have ("Accepted"), part
        of its section's heading, or a section no heading was found for, is
        the section the note itself is in.
        """
        key = _key(heading.strip(_TRIM))
        if not key:
            return ()
        led = [s for s in self._sections if self._heading(s) == key]
        if not led and key not in _LIST_NAMES:
            lines = self._led_by(key)
            if lines:
                return lines
        if not led and note is not None:
            led = [
                s
                for s in self._sections
                if self._holds(s, note) and self._may_name(key, s)
            ]
        return tuple(line for s in led for line in self._lines[s.start : s.end])

    def _heading(self, section: _Section) -> str | None:
        return (
            _list_name(self._lines[section.start]) if section.headed else None
        )

    def _may_name(self, key: str, section: _Section) -> bool:
        heading = self._heading(section)
        return (
            heading is None
            or key in _LIST_NAMES
            or key in heading
            or key.startswith(heading)
        )

    def _holds(self, section: _Section, passage: Passage) -> bool:
        first = self._lines[section.start]
        last = self._lines[section.end - 1]
        return first.start <= passage.start < last.end

    def _led_by(self, key: str) -> tuple[Passage, ...]:
        """The lines that begin with the heading and go on past it."""
        return tuple(
            line
            for line in self._lines
            if (found := _list_name(line)).startswith(key)
            and _LEADS.match(found, len(key))
        )

    def table_title(self, passage: Passage) -> str | None:
        """The title of the table the passage sits in, if any: the nearest
        "Table N:" line above it. A row alone does not say which list it
        is on."""
        titles = [
            match.group().strip()
            for match in _TABLE_TITLE.finditer(self._text, 0, passage.start)
        ]
        return titles[-1] if titles else None

    def list_name(self, passage: Passage) -> str | None:
        """The named list an item is under ("Not Accepted"), led by its
        section's heading where the page shows one ("Metals, Not
        Accepted"), or the line announcing it ("Compost these items"); None
        when neither is close above, or a line between may refuse."""
        name = self._list_line(passage)
        if name is None:
            return self._announced(passage)
        found = self._lines[name].text.strip(_TRIM)
        heading = self._list_heading(name)
        return (
            found
            if heading is None
            else f"{self._lines[heading].text.strip(_TRIM)}, {found}"
        )

    def _announced(self, passage: Passage) -> str | None:
        """The nearest announcement above the item with no refusing line
        between, on a page whose lists have no names of the usual kind."""
        if self._sections:
            return None
        above = [line for line in self._lines if line.end <= passage.start]
        no_trash = labelled = False
        for line in reversed(above[-MAX_ANNOUNCED_LINES:]):
            if _announces(line):
                return line.text if labelled or not no_trash else None
            if _NO_TRASH.fullmatch(_key(line.text)):
                no_trash = True
            elif no_trash and _CART.fullmatch(_key(line.text)):
                labelled = True
            # "No trash" off the cart may head a list of its own.
            elif no_trash or _may_refuse(line):
                return None
        return None

    def _list_line(self, passage: Passage) -> int | None:
        """The line naming the passage's list. The start of another section
        ends the list; with none below, as in a page's last section, a line
        more than MAX_LIST_LINES further down is not on it."""
        section = next(
            (s for s in self._sections if self._holds(s, passage)), None
        )
        above = [
            i
            for i, line in enumerate(self._lines)
            if line.end <= passage.start
            and (section is None or i >= section.start)
        ]
        if section is None or section.end == len(self._lines):
            above = above[-MAX_LIST_LINES:]
        return next(
            (
                i
                for i in reversed(above)
                if _list_name(self._lines[i]) in _LIST_NAMES
            ),
            None,
        )

    def _list_heading(self, name: int) -> int | None:
        """The heading of the section the list is in, if it has one that
        leads named lists rather than an answer."""
        return next(
            (
                s.start
                for s in self._sections
                if s.headed
                and s.start < name < s.end
                and _list_name(self._lines[s.start + 1]) in _LIST_NAMES
            ),
            None,
        )

    def _list_window(self, passage: Passage) -> str | None:
        """The list's heading and name, then the passage's lines and one on
        each side that is on the same list; None outside a named list.

        The next list's name right under the last item would read as that
        item's own list."""
        name = self._list_line(passage)
        if name is None:
            return None
        heading = self._list_heading(name)
        starts = {s.start for s in self._sections}
        end = next(
            (
                i
                for i in range(name + 1, len(self._lines))
                if i in starts or _list_name(self._lines[i]) in _LIST_NAMES
            ),
            len(self._lines),
        )
        inside = [
            i
            for i in range(name + 1, end)
            if self._lines[i].start < passage.end
            and passage.start < self._lines[i].end
        ]
        if not inside:
            return None
        near = range(max(inside[0] - 1, name + 1), min(inside[-1] + 2, end))
        shown = [name, *near] if heading is None else [heading, name, *near]
        return "\n".join(self._lines[i].text for i in shown)

    def throw_out_line(self) -> str | None:
        """The page's sentence telling people to throw out what it does
        not take ("When in doubt, throw it out!"), if it has one."""
        return next(
            (
                line.text[:MAX_WINDOW_CHARS]
                for line in self._clauses
                if _THROW_OUT.search(line.text)
            ),
            None,
        )

    def table_row(self, passage: Passage) -> str | None:
        """The row the passage sits in as a sentence: its table's title,
        then each cell named by its column heading; None outside a row."""
        row = self._row(passage)
        if row is None:
            return None
        named = "; ".join(
            f"{heading.strip()} is {cell.strip()}"
            if heading.strip()
            else cell.strip()
            for heading, cell in zip(row.headings, row.cells, strict=True)
            if cell.strip()
        )
        return f"{row.title}. {named}."

    def without_class(self, passage: Passage) -> Passage:
        """The passage less its row's leading material class ("Metal"),
        which names the group of rows and not the item. A first cell under
        any other heading may be the item, so it stays."""
        row = self._row(passage)
        if row is None or row.headings[0].strip().casefold() != CLASS_HEADING:
            return passage
        start = row.start + len(row.cells[0]) + 1
        row_end = row.start + len("\t".join(row.cells))
        if passage.start >= start or not start < passage.end <= row_end:
            return passage
        return Passage(start, passage.end, self._text[start : passage.end])

    def _row(self, passage: Passage) -> _Row | None:
        """The table row the passage starts in.

        The reader splits a PDF row's cells by tabs. The header is the row
        of cells right under a "Table N:" title, or under its one wrapped
        line; rows follow it, with at most a page break's few lines
        between. None for the header itself, a row shaped unlike it, or
        cells under no such title.
        """
        start = self._text.rfind("\n", 0, passage.start) + 1
        end = self._text.find("\n", passage.start)
        row = self._text[start : len(self._text) if end < 0 else end]
        titles = list(_TABLE_TITLE.finditer(self._text, 0, start))
        if "\t" not in row or not titles:
            return None
        below = self._text[titles[-1].start() : start].split("\n")[:-1]
        header_at = next(
            (i for i, line in enumerate(below) if "\t" in line), None
        )
        if header_at is None or header_at > MAX_TITLE_LINES:
            return None
        header = below[header_at]
        if row == header or _longest_gap(below[header_at:]) > MAX_BREAK_LINES:
            return None
        headings = header.split("\t")
        cells = row.split("\t")
        if len(cells) != len(headings):
            return None
        title = " ".join(" ".join(below[:header_at]).split())
        return _Row(start, title, headings, cells)

    def window(self, passage: Passage) -> str:
        """The passage's lines and one line on each side (D13), under the
        name of the list they are on, if any."""
        listed = self._list_window(passage)
        if listed is not None and len(listed) <= MAX_WINDOW_CHARS:
            return listed
        for spans in (self._lines, self._clauses):
            window = self._around(spans, passage)
            if len(window) <= MAX_WINDOW_CHARS:
                return window
        spare = max(MAX_WINDOW_CHARS - len(passage.text), 0)
        end = min(
            passage.start + MAX_WINDOW_CHARS - spare // 2, len(self._text)
        )
        start = max(end - MAX_WINDOW_CHARS, 0)
        return self._text[start : start + MAX_WINDOW_CHARS]

    def _around(self, spans: list[Passage], passage: Passage) -> str:
        inside = [
            i
            for i, span in enumerate(spans)
            if span.start < passage.end and passage.start < span.end
        ]
        if not inside:
            return passage.text
        first = spans[max(inside[0] - 1, 0)]
        last = spans[min(inside[-1] + 1, len(spans) - 1)]
        return self._text[first.start : last.end]
