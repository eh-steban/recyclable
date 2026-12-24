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
    about a #7, unless the item's words `said` leave something out too."""
    qualifier = rule.qualifier or ""
    if (
        _EXCLUDING.isdisjoint(said)
        and word in words_of(qualifier)
        and word not in _states(qualifier)
    ):
        return False
    texts = (rule.qualifier or "", rule.source_quote, *rule.preparation_steps)
    return any(word in words_of(text) for text in texts)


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
    negated: Collection[str] = frozenset(),
) -> WordReading:
    """Sort the checked words against the known qualifiers and the
    current rules on the item's matched materials, on every layer."""
    qualifiers: list[str] = []
    uncovered: list[str] = []
    unrecognized: list[str] = []
    for word in checked:
        if word not in known or word in negated:
            unrecognized.append(word)
            continue
        qualifiers.append(word)
        if not any(names_word(rule, word, checked) for rule in rules):
            uncovered.append(word)
    return WordReading(tuple(qualifiers), tuple(uncovered), tuple(unrecognized))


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
