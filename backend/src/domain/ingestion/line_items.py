"""A line that names several items: which of its words name each one (D55).

"Plastic cutlery and straws" makes a rule on plastic straws. Read against
the whole line, that rule looks narrower than its quote, so Jev is given
the line's own words for its item: "Plastic straws", with what it is made
of, since a straw can be steel or paper.
"""

import re
from collections.abc import Sequence
from typing import Final

from src.domain.knowledge_base.taxonomy import singular

_PART: Final = re.compile(
    r"[,;:()]|\b(?:and|or|like|including|such as)\b", re.IGNORECASE
)
_WORD: Final = re.compile(r"[^\W_]+(?:-[^\W_]+)*")


def _written(text: str) -> list[str]:
    found: list[str] = _WORD.findall(text)
    return found


def _words(text: str) -> list[str]:
    return [singular(w) for w in _written(text.casefold())]


def _found(word: str, texts: Sequence[str]) -> str | None:
    """The word as the first of the texts holding it writes it."""
    return next(
        (
            written
            for text in texts
            for written in _written(text)
            if singular(written.casefold()) == word
        ),
        None,
    )


def item_words(
    line: str, material: str, materials: Sequence[str]
) -> str | None:
    """The line's words for the material, one of the `materials` it names;
    None when no part names it by a word that sets it apart.

    The part is the one with the words fewest of the materials share. A
    word items share is written once, before the first ("Plastic cutlery
    and straws") or after the last ("Window or automotive glass"), and is
    joined back to the part.
    """
    parts = [p.strip(" .") for p in _PART.split(line)]
    wanted = _words(material)
    if not wanted:
        return None
    held = [set(_words(m)) for m in materials]
    weights = {w: 1 / max(sum(w in m for m in held), 1) for w in wanted}
    scores = [
        sum(weight for w, weight in weights.items() if w in _words(part))
        for part in parts
    ]
    at = max(range(len(parts)), key=lambda i: scores[i])
    part, own = parts[at], _words(parts[at])
    apart = max(weights.values())
    if not any(weights[w] == apart for w in wanted if w in own):
        return None
    if wanted[-1] not in own:
        head = _found(wanted[-1], parts[at + 1 :])
        return part if head is None else f"{part} {head}"
    before = [
        written
        for w in wanted[:-1]
        if w not in own and (written := _found(w, parts[:at][::-1])) is not None
    ]
    return " ".join([*before, part])
