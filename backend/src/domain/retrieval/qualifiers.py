"""Qualifier recognition: which of the item's words pick a rule, which are
refused, and which are only noted (D28, D60, D71, D72; Task 3.5).

A word is checked unless it is a function word or a word of a matched
material's name or matched alias. A checked word is a known qualifier
when it is a whole word of a current rule's `qualifier`; it is covered
when a current rule on the item's matched material names it in its
qualifier, quote or preparation steps.
"""

import itertools
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from src.domain.knowledge_base.material import Material, MaterialAlias
from src.domain.knowledge_base.rule import Rule
from src.domain.knowledge_base.words import words_of

# Function words, never checked as qualifiers or noted as unrecognized.
QUALIFIER_STOPWORDS: Final = frozenset(
    {"a", "an", "the", "and", "or", "of", "for", "with", "my", "in", "on", "to"}
)

# A qualifier right after one of these is negated and picks no rule (D74).
NEGATIONS: Final = frozenset({"non", "not", "no"})


@dataclass(frozen=True, slots=True)
class WordReading:
    """The checked words: known qualifiers a rule names, known qualifiers
    none names, and the rest."""

    qualifiers: tuple[str, ...] = ()
    uncovered: tuple[str, ...] = ()
    unrecognized: tuple[str, ...] = ()


def names_word(rule: Rule, word: str) -> bool:
    """Whether the rule names `word`, as a whole word, in its qualifier,
    quote or preparation steps."""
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
        if not any(names_word(rule, word) for rule in rules):
            uncovered.append(word)
    return WordReading(tuple(qualifiers), tuple(uncovered), tuple(unrecognized))


def pick_rules(
    rules: Sequence[Rule], words: Collection[str]
) -> tuple[Rule, ...] | Mapping[str, tuple[Rule, ...]]:
    """The rules that decide one layer: those naming one of `words`, else
    its unqualified rules. A layer holding only qualified rules, none
    named, gives one line per qualifier instead (TR-16)."""
    named = tuple(r for r in rules if any(names_word(r, w) for w in words))
    if named:
        return named
    unqualified = tuple(r for r in rules if r.qualifier is None)
    if unqualified or not rules:
        return unqualified
    lines: dict[str, tuple[Rule, ...]] = {}
    for rule in rules:
        if rule.qualifier is not None:
            lines[rule.qualifier] = (*lines.get(rule.qualifier, ()), rule)
    return lines
