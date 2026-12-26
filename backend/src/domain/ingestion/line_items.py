"""A line that names several items: which of its words name each one (D55).

"Plastic cutlery and straws" makes a rule on plastic straws. Read against
the whole line, that rule looks narrower than its quote, so Jev is given
the line's own words for its item: "Plastic straws", with what it is made
of, since a straw can be steel or paper. A flyer's plain list is also
split here for the quote each of its rules keeps (D68).
"""

import re
from collections.abc import Sequence
from typing import Final

from src.domain.knowledge_base.taxonomy import (
    kind_of,
    same_substance,
    singular,
    varies,
)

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


# A line with one of these says more than its items' names.
_NOT_PLAIN: Final = re.compile(r"[;:.()]|\s[-\u2013\u2014]\s")


def pairs_apart(line: str, materials: Sequence[str]) -> str:
    """The line with each pair of its `materials` written as two items:
    "Aluminum & Steel Cans" as "Aluminum Cans, Steel Cans". Jev reads a pair
    as one item, wider than either rule (D71). Only a plain list is
    rewritten: a condition or a "no" may be said of both halves.
    """
    if _NOT_PLAIN.search(line) or not _SAYS_MORE.isdisjoint(_words(line)):
        return line

    def named(text: str) -> set[str]:
        said = set(_words(text))
        whole = {m for m in materials if set(_words(m)) <= said}
        return whole or {
            m for m in materials if set(kind_of(m).form.split()) <= said
        }

    def apart(part: str) -> str:
        first, _, last = (half.strip() for half in part.partition("&"))
        if not first or not last or "&" in last:
            return part
        if not named(first):
            first = f"{first} {last.split()[-1]}"
        both = named(first), named(last)
        return f"{first}, {last}" if all(both) and both[0] != both[1] else part

    return ", ".join(apart(part) for part in line.split(", "))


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


_INSIDE: Final = re.compile(r"\([^)]*\)")
# Words that tell a person what to do or not: a part saying one is no name.
_SAYS_MORE: Final = frozenset(
    {"accepted", "all", "allowed", "at", "except", "in", "must", "never"}
    | {"no", "not", "only", "prohibited", "remove", "to", "unless", "with"}
    | {"without"}
)
# May open a list beside its first item's name without speaking for the rest.
_PLAIN: Final = frozenset({"and", "beverage", "food", "or"})


def own_part(line: str, material: str, materials: Sequence[str]) -> str | None:
    """The part of a flyer's plain list that names one of its `materials`,
    as the page writes it: "Eggshells" of "Dairy, Eggshells, Fruits".

    None, so the line is quoted whole, unless every part is a capitalized
    name ending in some material's last word. A condition or a "no" said once
    for all ("Prohibited: ...", "Empty bottles, cans", "... (not accepted)")
    would be lost to every other item (D68).
    """
    texts = [t.strip() for t in re.split(r",(?![^()]*\))", line)]
    if len(texts) < 2 or "(" in texts[-1]:
        return None
    if re.search(r"[;:.()]", _INSIDE.sub(" ", line)):
        return None
    names = [_words(m) for m in materials]
    heads = {words[-1] for words in names if words}
    parts = [(t, _words(_INSIDE.sub(" ", t))) for t in texts]
    if not all(
        text[:1].isupper()
        and words
        and words[-1] in heads
        and _SAYS_MORE.isdisjoint(words)
        for text, words in parts
    ):
        return None
    first, *rest = [words for _, words in parts]
    known = _PLAIN.union(*names)
    if not all(w in known or kind_of(w).made_of is not None for w in first):
        return None
    wanted = _words(material)
    if not wanted:
        return None

    def anothers(words: list[str]) -> bool:
        """Another item's part: "Aerosol Cans" is not the metal can's."""
        return any(
            other[-1:] == wanted[-1:]
            and set(other) <= set(words)
            and (set(wanted) < set(other) or not set(wanted) <= set(words))
            for other in names
            if other != wanted
        )

    held = [p for p in parts if wanted[-1] in p[1] and not anothers(p[1])]
    whole = [p for p in held if set(wanted) <= set(p[1])]
    if len(found := whole or held) != 1:
        return None
    text, words = found[0]
    # "Foam Cups, Plates" may say foam once for both.
    said_once = set(first).difference(words, *rest)
    return None if said_once & set(wanted) else text


_CLAUSE: Final = re.compile(r"[,;:()]")
# Words on an item's state: "Clean newspapers" still names it "newspaper".
_STATE: Final = frozenset(
    {"clean", "dry", "empty", "flattened", "loose", "old", "used", "all"}
)


def bare_name(line: str, material: str) -> str | None:
    """The material's name less what it is made of, when the line itself
    writes the item so: "Magazines" for "paper magazine", whose "paper" is
    the section heading's (D62).

    None when the line says what the item is made of, by itself ("Gloves
    (plastic)") or for items it joins ("Plastic cutlery and straws"), and
    when the bare word would leave it open.
    """
    kind = kind_of(material)
    made_of = kind.made_of
    # "Scrap metal" is its own whole name.
    if made_of is None or kind_of(kind.form).made_of or varies(kind.form):
        return None
    form = kind.form.split()
    clauses = [
        [_words(part) for part in _PART.split(clause)]
        for clause in _CLAUSE.split(line)
    ]
    for nth, parts in enumerate(clauses):
        # "Gloves (plastic)": the clause right after may say it alone.
        after = clauses[nth + 1][0] if nth + 1 < len(clauses) else []
        for at, part in enumerate(parts):
            if [w for w in part if w not in _STATE] == form:
                shared = any(_says(p[:-1], made_of) for p in parts[:at])
                said = len(after) == 1 and _says(after, made_of)
                return None if shared or said else kind.form
    return None


def _says(words: Sequence[str], made_of: str) -> bool:
    said = kind_of(" ".join(words)).made_of
    return said is not None and same_substance(said, made_of)
