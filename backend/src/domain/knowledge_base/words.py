"""The words of a text as item matching reads them."""

import re
from collections.abc import Iterable
from difflib import SequenceMatcher
from typing import Final

_WORD = re.compile(r"[^\W_]+")

# A word right after one of these is negated (D74).
NEGATIONS: Final = frozenset({"non", "not", "no"})

# How alike a misspelled word and a name's word must be for the name to
# cover it: "piza" and "pizza" are, "greasy" and "glass" are not.
_CLOSE_WORD_RATIO = 0.75


def words_of(text: str) -> tuple[str, ...]:
    """Lowercased runs of letters and digits; punctuation and hyphens
    split words, so "Non-greasy" reads as "non", "greasy"."""
    return tuple(_WORD.findall(text.casefold()))


def uncovered_words(
    words: Iterable[str], names: Iterable[str]
) -> tuple[str, ...]:
    """The words no word of `names` spells or nearly spells, for a match
    by similarity, whose words need not equal the name's."""
    covered = {w for name in names for w in words_of(name)}
    return tuple(
        word
        for word in words
        if not any(
            SequenceMatcher(None, word, other).ratio() >= _CLOSE_WORD_RATIO
            for other in covered
        )
    )
