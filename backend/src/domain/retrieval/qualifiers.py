"""Qualifier recognition: which of the item's words pick a rule, which are
refused, and which are only noted (D28, D60, D71, D72; Task 3.5).

A word is checked unless it is a function word or a word of a matched
material's name or matched alias. A checked word is a known qualifier
when it is a whole word of a current rule's `qualifier`; it is covered
when a current rule on the item's matched material names it in its
qualifier, quote or preparation steps.
"""

import itertools
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from src.domain.knowledge_base.material import Material, MaterialAlias
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition, Rule
from src.domain.knowledge_base.taxonomy import singular
from src.domain.knowledge_base.words import NEGATIONS, words_of

# Function words, never checked as qualifiers or noted as unrecognized.
QUALIFIER_STOPWORDS: Final = frozenset(
    {"a", "an", "the", "and", "or", "of", "for", "with", "my", "in", "on", "to"}
)

# A qualifier with one of these names what its line leaves out.
_EXCLUDING: Final = NEGATIONS | {"except", "excluding", "other", "without"}

# "Don't" is read as two words.
_RULED_OUT: Final = NEGATIONS | {"don", "needn", "never", "without"}

# In a line's text, these leave out the next word ("un-coated") or the rest
# of their clause ("except wax coated"); "free of" does the latter too.
_LEAVES_NEXT: Final = frozenset({"non", "un"})
_LEAVES_REST: Final = (_EXCLUDING | _RULED_OUT) - _LEAVES_NEXT - {"other"}
_CLAUSE: Final = re.compile(r"[,;.()\t\n]")

# "Over 5 gallons" is not a line on a 5-gallon bucket.
_BEYOND: Final = re.compile(
    r"\b(?:over|(?:bigger|greater|larger|longer|more) than)\s+(\d+)\b",
    re.IGNORECASE,
)

# A line for sizes over one, with its number and unit; and the size an item
# states: "5", "5.5", "5 1/2", "3-5".
_LIMIT: Final = re.compile(
    r"\bover\s+(?P<most>\d+)\s+(?P<unit>[a-z]+)\b", re.IGNORECASE
)
_SIZE: Final = re.compile(
    r"(?<![\d.,/])(?P<size>\d+(?:\.\d+)?)"
    + r"(?P<part>\s*[\u00bc-\u00be]|\s+(?:and\s+)?\d+/\d+|\s+and\s+a\s+half)?"
    + r"(?:\s*(?:-|\u2013|to)\s*(?P<high>\d+(?:\.\d+)?))?"
    + r"[\s+-]*(?:u\.?s\.?\s+)?(?P<unit>[a-z]+)",
    re.IGNORECASE,
)
_UNITS: Final = {"gal": "gallon"}
# A count or a label beside the size: "2 5-gallon", "#2".
_COUNTED: Final = re.compile(r"^\s*\d+\s+(?=\d+\b(?!/))|#\d\b")
# What makes a size more than its number; "more than one handle" does not.
_AT_LEAST: Final = re.compile(
    r"[>+\u2265]|\b(?:beyond|exceed(?:s|ing)?|excess|least|min|minimum|plus"
    + r"|upwards?|(?:and|or) up"
    + r"|(?:above|bigger|greater|larger|longer|more|over)"
    + r"(?!\s+than\s+(?!an?\s+\d|\d)))\b",
    re.IGNORECASE,
)
_LESS: Final = re.compile(r"[<\u2264]|\b(?:below|less|under)\b", re.IGNORECASE)
_NOT_MORE: Final = re.compile(
    r"\b(?:no|not)\s+(?:\w+ing|\w+)(?:\s+than)?\b", re.IGNORECASE
)

# Ways to say "over" a size, read as that word when no rule uses them.
_OVER: Final = frozenset(
    {"above", "bigger", "greater", "larger", "longer", "more", "over"}
)

# Plastics are labeled with one digit: "#5", "number 5".
_LABEL_RANGE: Final = re.compile(r"#(?P<low>\d)\s*[-\u2013]\s*#?(?P<high>\d)\b")
_LABEL: Final = re.compile(r"(?:#|\bnumber)\s*(\d)\b", re.IGNORECASE)

# What parts a qualifier's choices, unless words link them all to one
# thing: "attached to bottle or jar" is not the choice "jar".
_LISTED: Final = re.compile(r",|\bor\b", re.IGNORECASE)
_LINKING: Final = frozenset(
    {"for", "from", "in", "of", "on", "than", "to", "with"}
)


@dataclass(frozen=True, slots=True)
class WordReading:
    """The checked words: known qualifiers a rule names, known qualifiers
    none names, and the rest."""

    qualifiers: tuple[str, ...] = ()
    uncovered: tuple[str, ...] = ()
    unrecognized: tuple[str, ...] = ()


def names_word(rule: Rule, word: str, said: Collection[str] = ()) -> bool:
    """Whether the rule names `word`, as a whole word, in its qualifier,
    quote or preparation steps. A line "without the #1-7 stamp" is not
    about a #7, unless the item's words `said` leave something out too, and
    a line on "#7" is about no other number its quote gives. Nor does a line
    that takes the item name what its text rules out: "un-coated" names no
    coated plate."""
    qualifier = rule.qualifier or ""
    own = words_of(qualifier)
    if word.isdigit() and word not in own and any(w.isdigit() for w in own):
        return False
    if (
        _EXCLUDING.isdisjoint(said)
        and word in own
        and word not in _states(qualifier)
    ):
        return False
    if word in _BEYOND.findall(qualifier) and _OVER.isdisjoint(said):
        return False
    if word in own:
        return True
    return any(
        word in (_kept(text) if _takes(rule) else words_of(text))
        or word in _labels(text)
        for text in (rule.source_quote, *rule.preparation_steps)
    )


def _kept(text: str) -> set[str]:
    """The words of a line's text, less those it rules out."""
    kept: set[str] = set()
    for clause in _CLAUSE.split(text):
        before = ""
        for word in words_of(clause):
            if word in _LEAVES_REST or (before, word) == ("free", "of"):
                break
            if before not in _LEAVES_NEXT:
                kept.add(word)
            before = word
    return kept


def _labels(text: str) -> set[str]:
    """The numbers a range of labels takes in: "#1-6" is also a #5. Empty
    when the text gives several or leaves something out, as it may then not
    take them all."""
    ranges = list(_LABEL_RANGE.finditer(text))
    if len(ranges) != 1 or _EXCLUDING.intersection(words_of(text)):
        return set()
    low, high = int(ranges[0]["low"]), int(ranges[0]["high"])
    return {str(number) for number in range(low, high + 1)}


def checked_words(
    leftover: Iterable[str], names: Iterable[str]
) -> tuple[str, ...]:
    """The leftover words, once each, less function words and the words
    of every matched name and alias (D60)."""
    covered = {w for name in names for w in words_of(name)}
    return tuple(
        dict.fromkeys(
            w
            for w in leftover
            if w not in QUALIFIER_STOPWORDS and w not in covered
        )
    )


def analogy_words(alias: MaterialAlias, material: Material) -> tuple[str, ...]:
    """A marked alias's extra words, which pick a rule as qualifiers do
    (D72); an unmarked alias has none."""
    if not alias.analogy:
        return ()
    own = set(words_of(material.canonical_name)) | QUALIFIER_STOPWORDS
    return tuple(w for w in words_of(alias.alias) if w not in own)


def negated_words(text: str) -> frozenset[str]:
    """The words that follow a negation word, as "greasy" in
    "non-greasy pizza box" (D74)."""
    words = words_of(text)
    return frozenset(
        word
        for before, word in itertools.pairwise(words)
        if before in NEGATIONS
    )


def read_words(
    checked: Sequence[str],
    known: Collection[str],
    rules: Sequence[Rule],
    item: str = "",
) -> WordReading:
    """Sort the checked words against the known qualifiers and the
    current rules on the item's matched materials, on every layer. `item`
    is the whole text they come from."""
    negated = negated_words(item)
    checked = _against_limit(checked, rules, item)
    qualifiers: list[str] = []
    uncovered: list[str] = []
    unrecognized: list[str] = []
    sized = any(word.isdigit() for word in checked)
    for said in checked:
        word = "over" if sized and said in _OVER - {*known} else said
        if word not in known or said in negated:
            unrecognized.append(said)
            continue
        qualifiers.append(word)
        in_passing = word == "food" and _HOLDS_FOOD.search(item) is not None
        if in_passing or not any(
            names_word(rule, word, checked) for rule in rules
        ):
            uncovered.append(word)
    return WordReading(tuple(qualifiers), tuple(uncovered), tuple(unrecognized))


def _against_limit(
    checked: Sequence[str], rules: Sequence[Rule], item: str
) -> Sequence[str]:
    """The checked words, with the size the item states read against the
    size a line starts over: "4 gallon" as that line's "5", "6.5 gallon" as
    "over 5". A size this cannot read plainly is left out, so the lookup
    asks which line holds."""
    limits = {
        (int(m["most"]), singular(m["unit"].lower()))
        for rule in rules
        if (m := _LIMIT.search(rule.qualifier or "")) is not None
    }
    text = _COUNTED.sub(" ", item)
    if not item or len(limits) != 1:
        return checked
    [(most, unit)] = limits
    if not any(c.isdigit() for c in text):
        # The number is a label or a count, not the line's size.
        return [w for w in checked if w != str(most)]
    stated = [
        m
        for m in _SIZE.finditer(text)
        if (u := singular(m["unit"].lower())) == unit or _UNITS.get(u) == unit
    ]
    unread = text
    for m in stated:
        unread = unread.replace(m.group(), " ", 1)
    said_more = _AT_LEAST.search(_NOT_MORE.sub(" ", text)) is not None
    sizes = [float(m["high"] or m["size"]) for m in stated]
    over = any(
        size > most or (size == most and (m["part"] or said_more))
        for size, m in zip(sizes, stated, strict=True)
    )
    plain = len(stated) == 1 and not any(c.isdigit() for c in unread)
    read = {
        *_OVER,
        "than",
        *(w for m in stated for w in words_of(m.group())),
        *(w for m in _AT_LEAST.finditer(text) for w in words_of(m.group())),
    }
    rest = [w for w in checked if w not in read and not w.isdigit()]
    if not plain or (said_more and not over) or (over and _LESS.search(text)):
        return rest
    return (*rest, *(("over",) if over else ()), str(most))


def picks_line(
    lines: Mapping[str, tuple[Rule, ...]], item: str, material: Material
) -> tuple[Rule, ...] | None:
    """The one line whose qualifier the item names: a "cereal box" is the
    paperboard box "cereal or cracker". One of the qualifier's choices must
    be said whole, in more than the material's own words: a "paper clip" is
    not "attached to paper", nor a "pet food box" one for "frozen food".

    None when that leaves no line or several, when the lines differ on what
    to do, so no word picks between yes and no (D72, D76), or when a
    qualifier says what a line is not.
    """
    if any(_EXCLUDING.intersection(words_of(q)) for q in lines):
        return None
    every = [rule for rules in lines.values() for rule in rules]
    if len({(r.accepted_status, r.disposition) for r in every}) > 1:
        return None
    negated = negated_words(item)
    said = _stems(w for w in words_of(item) if w not in negated)
    own = _stems(words_of(material.canonical_name))
    named = [
        rules
        for qualifier, rules in lines.items()
        if any(c <= said and not c <= own for c in _choices(qualifier))
    ]
    return named[0] if len(named) == 1 else None


def says_state(qualifier: str, item: str) -> bool:
    """Whether the item says one of a qualifier's choices whole: a "wet
    newspaper" is "wet or greasy", a "food box" not "food-soiled". False
    for a qualifier that says what its line is not."""
    if _EXCLUDING.intersection(words_of(qualifier)):
        return False
    negated = negated_words(item)
    said = _stems(w for w in words_of(item) if w not in negated)
    return any(choice <= said for choice in _choices(qualifier))


def is_line_on(rule: Rule, item: str, leftover: Collection[str]) -> bool:
    """Whether the rule is on the very state the item says, its words
    `leftover` saying nothing else: a line on "#7" for a #7 container, or a
    plain one that gives "#1-6" for a #5. A size or a count is no label."""
    more = {w for w in leftover if w not in QUALIFIER_STOPWORDS}
    numbers = {w for w in more if w.isdigit()}
    if not numbers.issubset(_LABEL.findall(item)):
        return False
    if numbers:
        more.discard("number")
    if rule.qualifier is None:
        return (
            bool(more)
            and more == numbers
            and all(names_word(rule, w) for w in numbers)
        )
    return says_state(rule.qualifier, item) and more.issubset(
        words_of(rule.qualifier)
    )


def agrees_with(line: Rule, others: Iterable[Rule]) -> bool:
    """Whether a line on a class may speak for the items `others` are on
    (D96): it never lifts a refusal, nor speaks of a cart they are not for."""
    if line.accepted_status is AcceptedStatus.REJECTED:
        return all(
            rule.accepted_status is AcceptedStatus.REJECTED
            or rule.disposition is Disposition.CURBSIDE_RECYCLE
            for rule in others
        )
    return all(
        _takes(rule) and rule.disposition is line.disposition for rule in others
    )


def lines_of_class(
    own: Sequence[Rule],
    class_rules: Iterable[Rule],
    item: str,
    reading: WordReading,
) -> list[Rule]:
    # A dirty word no rule names is left to `taken_once_clean` (D95).
    said = {
        *reading.uncovered,
        *(w for w in reading.unrecognized if w not in _WASHED_OFF),
    }
    return [
        rule
        for rule in class_rules
        if is_line_on(rule, item, said) and agrees_with(rule, own)
    ]


def _takes(rule: Rule) -> bool:
    return rule.accepted_status in (
        AcceptedStatus.ACCEPTED,
        AcceptedStatus.CONDITIONAL,
    )


# Compost may take a dirty item, so these refuse only what every rule
# sends to the trash.
_DIRTYING: Final = frozenset({"dirty", "greasy", "moldy", "soiled", "wet"})


def refused_in_any_state(rules: Sequence[Rule], words: Collection[str]) -> bool:
    """Whether every one of the city's `rules` sends the item to the trash,
    and `words` only say that it is dirty (D90)."""
    return (
        any(rule.qualifier is None for rule in rules)
        and all(
            rule.accepted_status is AcceptedStatus.REJECTED
            and rule.disposition is Disposition.LANDFILL
            for rule in rules
        )
        and _DIRTYING.issuperset(words)
    )


# Food or grease can be washed off; a wet item is not dirty.
_WASHED_OFF: Final = (_DIRTYING - {"wet"}) | {"food", "residue"}
# "Pet food can" says what a can is for; "can with food" that it is dirty.
_HOLDS_FOOD: Final = re.compile(
    r"\b(?:with|full of)\s+(?:\w+\s+)?food\b", re.IGNORECASE
)
_ASKS_CLEAN: Final = re.compile(r"\bfree of food\b|\brinsed?\b", re.IGNORECASE)


def taken_once_clean(
    rules: Sequence[Rule], words: Iterable[str]
) -> tuple[str, ...]:
    """Those of `words` that say the item is dirty, when each of the city's
    `rules` takes it in the recycling cart and asks for it clean (D95)."""
    if not rules or not all(
        _takes(rule)
        and rule.disposition is Disposition.CURBSIDE_RECYCLE
        and any(_asks_clean(step) for step in rule.preparation_steps)
        for rule in rules
    ):
        return ()
    return tuple(w for w in words if w in _WASHED_OFF)


def _asks_clean(step: str) -> bool:
    return _ASKS_CLEAN.search(step) is not None and _RULED_OUT.isdisjoint(
        words_of(step)
    )


def _stems(words: Iterable[str]) -> set[str]:
    return {singular(w) for w in words if w not in QUALIFIER_STOPWORDS}


def _choices(qualifier: str) -> list[set[str]]:
    """What a qualifier lists: "cereal or cracker" is two choices. A size
    ("2 inches or larger") is one, as are choices one word links."""
    linked = _LINKING.intersection(words_of(qualifier))
    if linked or any(c.isdigit() for c in qualifier):
        return [_stems(words_of(qualifier))]
    return [_stems(words_of(p)) for p in _LISTED.split(qualifier)]


def _states(qualifier: str) -> tuple[str, ...]:
    """The states a qualifier is for; none it rules out ("non-greasy")."""
    return tuple(
        itertools.takewhile(lambda w: w not in _EXCLUDING, words_of(qualifier))
    )


def pick_rules(
    rules: Sequence[Rule], words: Collection[str]
) -> tuple[Rule, ...] | Mapping[str, tuple[Rule, ...]]:
    """The rules that decide one layer: those naming one of `words`, else
    its unqualified rules. A rule on that very state ("greasy") outweighs
    one that names no other of `words` and that one only in passing
    ("discard the greasy portion"). A layer holding only qualified rules,
    none named, gives one line per qualifier instead (TR-16)."""
    named = tuple(
        r for r in rules if any(names_word(r, w, words) for w in words)
    )
    if named:
        on_it = {
            w for r in named for w in _states(r.qualifier or "") if w in words
        }
        return (
            tuple(
                r
                for r in named
                if not on_it.isdisjoint(_states(r.qualifier or ""))
                or any(names_word(r, w, words) for w in words if w not in on_it)
            )
            or named
        )
    unqualified = tuple(r for r in rules if r.qualifier is None)
    if unqualified or not rules:
        return unqualified
    lines: dict[str, tuple[Rule, ...]] = {}
    for rule in rules:
        if rule.qualifier is not None:
            lines[rule.qualifier] = (*lines.get(rule.qualifier, ()), rule)
    return lines
