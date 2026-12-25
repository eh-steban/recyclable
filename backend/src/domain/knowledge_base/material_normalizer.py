"""MaterialNormalizer -- domain service interface, its port, and constants.

The NormalizationResult sum type lives in normalization_result.py in this
same module to keep the dependency direction acyclic (retrieval/ imports
from knowledge_base/ but not the reverse).

No model reads the text (D14): a name or alias the text contains
matches first, then trigram similarity. A form does not say what the
item is made of, so it never picks one material: said alone ("straw"),
it is Ambiguous when the place knows it in several substances (D100);
otherwise the materials of that form are only offered as closest.
"""

import itertools
import logging
from collections.abc import Sequence
from typing import Protocol

from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import (
    Material,
    MaterialAlias,
    MaterialId,
)
from src.domain.knowledge_base.material_repo import MaterialRepo
from src.domain.knowledge_base.normalization_result import (
    Ambiguous,
    NormalizationResult,
    Resolved,
    Uncertain,
)
from src.domain.knowledge_base.taxonomy import (
    ALWAYS_MADE_OF,
    is_container,
    is_item_word,
    kind_of,
    same_substance,
    singular,
    substance_of,
)
from src.domain.knowledge_base.words import NEGATIONS, uncovered_words, words_of

logger = logging.getLogger(__name__)

# Minimum pg_trgm similarity() for the top material to be trusted at all.
# Below this value the text is a miss, answered with the closest materials.
TRIGRAM_SIMILARITY_THRESHOLD: float = 0.6
# Minimum margin the top material must lead the second-best distinct
# material by to be Resolved rather than Ambiguous.
TRIGRAM_SIMILARITY_GAP: float = 0.15

# Maximum number of Ambiguous candidates, or closest materials, to surface.
AMBIGUOUS_CAP = 5


# ---------------------------------------------------------------------------
# MaterialAliasSearch port (trigram lookup)
# ---------------------------------------------------------------------------


class MaterialAliasSearch(Protocol):
    """Port for the pg_trgm alias similarity search.

    Contract:
    - Returns per-material MAX trigram similarity, ordered descending.
    - Only materials with similarity > 0 are included.
    - Multiple aliases for the same material are collapsed to their
      maximum similarity score (the GROUP BY material_id MAX(sim)
      operation). The resolution model relies on this: `second_sim`
      is the best similarity of the second-highest-scoring *distinct*
      material, not an alias row of the same material.
    - Results are ordered by max_sim descending.
    - Given a place, only aliases of the materials
      `MaterialRepo.find_on_place` returns are scored (INV-AUTH-002).
    """

    def search(
        self, query_text: str, place: JurisdictionId | None = None
    ) -> list[tuple[MaterialId, float]]: ...


# ---------------------------------------------------------------------------
# MaterialNormalizer concrete domain service
# ---------------------------------------------------------------------------


class MaterialNormalizerService:
    """Pure domain service -- no SQLAlchemy. All I/O via the injected
    ports (MaterialAliasSearch, MaterialRepo)."""

    _alias_search: MaterialAliasSearch
    _material_lookup: MaterialRepo

    def __init__(
        self,
        alias_search: MaterialAliasSearch,
        material_lookup: MaterialRepo,
    ) -> None:
        self._alias_search = alias_search
        self._material_lookup = material_lookup

    def normalize(
        self, query_text: str, place: JurisdictionId
    ) -> NormalizationResult:
        """Return Resolved | Ambiguous | Uncertain for query_text; only the
        place's materials are matched (D56)."""
        logger.debug("MaterialNormalizer.normalize: query=%r", query_text)
        materials = self._material_lookup.find_on_place(place)
        aliases = self._material_lookup.find_aliases_of(
            [m.id for m in materials]
        )
        words = _paper_if_a_coffee_cup(
            _with_dropped_letters(words_of(query_text), materials, aliases)
        )
        length, result = _contained(words, materials, aliases)
        if result is None and (kinds := _bare_sort(words, materials)):
            return kinds
        substance = isinstance(result, Resolved) and _is_substance(
            _matched_name(result)
        )
        formed = (
            # "Paper" says less of a "paper straw" than any known straw.
            _of_form(_made_of_it(words, result), materials, longer_than=0)
            if substance and isinstance(result, Resolved)
            else _of_form(words, materials, longer_than=length)
        )
        if result is None:
            result = self._similar(query_text, words, place)
            if formed and isinstance(result, Uncertain):
                result = Uncertain(closest=_closest(formed, result.closest))
        elif formed:
            # A "phone book" is no "book" when a paper phone book is known.
            others = (result.material,) if isinstance(result, Resolved) else ()
            result = Uncertain(
                closest=_closest(others, formed)
                if substance
                else _closest(formed, others)
            )
        if isinstance(result, Resolved):
            result = (
                Uncertain(closest=(result.material,))
                if _made_of_another(result, words)
                or _names_another_item(result, words)
                or _is_part_of_a_name(result, words)
                or _is_said_of_another(result, words)
                or _may_be_a_mug(result, words)
                else _children_of(result, materials)
            )
        if isinstance(result, Resolved) and _only_shredded(result):
            # Programs that take newspapers often refuse the shreds (D63).
            shreds = tuple(
                m for m in materials if "shredded" in words_of(m.canonical_name)
            )
            result = Uncertain(closest=_closest(shreds, (result.material,)))
        logger.debug("MaterialNormalizer result=%s", type(result).__name__)
        return result

    def _similar(
        self,
        query_text: str,
        words: tuple[str, ...],
        place: JurisdictionId,
    ) -> NormalizationResult:
        per_material_scores = self._alias_search.search(query_text, place)
        top_sim = per_material_scores[0][1] if per_material_scores else 0.0
        if top_sim >= TRIGRAM_SIMILARITY_THRESHOLD:
            return self._resolve_trigram(per_material_scores, words)
        logger.debug(
            "MaterialNormalizer trigram miss top_sim=%.3f < %.3f",
            top_sim,
            TRIGRAM_SIMILARITY_THRESHOLD,
        )
        closest = (
            self._material_lookup.find_by_id(mat_id)
            for mat_id, _ in per_material_scores[:AMBIGUOUS_CAP]
        )
        return Uncertain(closest=tuple(m for m in closest if m is not None))

    # ------------------------------------------------------------------
    # Text similarity resolution model
    # ------------------------------------------------------------------

    def _resolve_trigram(
        self,
        per_material_scores: list[tuple[MaterialId, float]],
        words: tuple[str, ...],
    ) -> NormalizationResult:
        """Apply the trigram resolution model (spec § Material normalizer)."""
        top_mat_id, top_sim = per_material_scores[0]
        second_sim = (
            per_material_scores[1][1]
            if len(per_material_scores) >= 2  # noqa: PLR2004
            else 0.0
        )
        gap = top_sim - second_sim

        if gap >= TRIGRAM_SIMILARITY_GAP:
            # Clear winner -- load and return Resolved.
            top_material = self._material_lookup.find_by_id(top_mat_id)
            if top_material is not None:
                spelled = self._best_name(words, top_material)
                return spelled or Uncertain(closest=(top_material,))
            # Orphaned alias -- see the close-cluster path below for why
            # this is logged at ERROR.
            logger.error(
                "MaterialNormalizer trigram orphaned alias: "
                "material_id=%s has alias rows but no material row",  # pyright: ignore[reportImplicitStringConcatenation]
                top_mat_id,
            )
            return Uncertain()

        # Close cluster -- collect candidates up to the cap. An orphaned
        # alias (alias row with no matching material row) is a
        # data-integrity anomaly; log at ERROR on both resolution paths so
        # it surfaces in production monitoring.
        candidates: list[Material] = []
        strong: set[MaterialId] = set()
        for mat_id, sim in per_material_scores[:AMBIGUOUS_CAP]:
            mat = self._material_lookup.find_by_id(mat_id)
            if mat is None:
                logger.error(
                    "MaterialNormalizer trigram orphaned alias: "
                    "material_id=%s has alias rows but no material row",  # pyright: ignore[reportImplicitStringConcatenation]
                    mat_id,
                )
                continue
            candidates.append(mat)
            if sim >= TRIGRAM_SIMILARITY_THRESHOLD:
                strong.add(mat.id)

        best = [
            spelled
            for m in candidates
            if (spelled := self._best_name(words, m)) is not None
            # A weak likeness counts only when it takes every word.
            and (m.id in strong or not spelled.leftover)
        ]
        if len(best) > 1:
            return Ambiguous(
                candidates=tuple(r.material for r in best),
                leftover=tuple(
                    w
                    for w in best[0].leftover
                    if all(w in r.leftover for r in best)
                ),
            )
        if best:
            return best[0]
        return Uncertain(closest=tuple(candidates))

    def _best_name(
        self, words: tuple[str, ...], material: Material
    ) -> Resolved | None:
        """The material with the one name or alias the words nearly spell
        best, and the words it leaves: only the matched name covers the
        user's words, as on a contained match. None when the words spell
        no name whole: "juice carton" shares a word with the alias "juice
        jug" but is not a jug."""
        names: list[tuple[MaterialAlias | None, str]] = [
            (None, material.canonical_name)
        ]
        names += [
            (a, a.alias)
            for a in self._material_lookup.find_aliases_of([material.id])
        ]
        scored = [
            (alias, uncovered_words(words, [name]), words_of(name))
            for alias, name in names
            if not uncovered_words(words_of(name), _may_spell(words, name))
        ]
        if not scored:
            return None
        # Fewest of the text's words left over, then most of the name's
        # own words spelled; the canonical name wins a tie.
        alias, leftover, _ = min(
            scored,
            key=lambda s: (
                len(s[1]),
                len(uncovered_words(s[2], words)) / max(len(s[2]), 1),
            ),
        )
        return Resolved(material, alias, leftover)


def _may_spell(words: tuple[str, ...], name: str) -> tuple[str, ...]:
    """The words that may misspell the name's: the "in" of "in the garbage
    can" is no "tin"."""
    return tuple(w for w in words if w not in _BEFORE_IT or w in words_of(name))


def _contained(
    words: tuple[str, ...],
    materials: Sequence[Material],
    aliases: Sequence[MaterialAlias],
) -> tuple[int, NormalizationResult | None]:
    """The materials whose name or alias the words hold, the longest
    name winning, and its length; None when the words hold none."""
    by_id = {m.id: m for m in materials}
    names: list[tuple[Material, MaterialAlias | None, tuple[str, ...]]] = [
        (m, None, words_of(m.canonical_name)) for m in materials
    ]
    names += [
        (m, None, short)
        for m in materials
        if (short := _short_name(m.canonical_name)) is not None
    ]
    # "Magazine" is the whole name of a paper magazine (D63).
    names += [
        (m, None, words_of(m.form))
        for m in materials
        if m.form is not None
        and m.form in ALWAYS_MADE_OF
        and _ends_an_item(words, words_of(m.form))
    ]
    names += [
        (by_id[a.material_id], a, words_of(a.alias))
        for a in aliases
        if a.material_id in by_id
    ]
    longest = 0
    found: dict[MaterialId, tuple[int, Resolved]] = {}
    for material, alias, name in names:
        start = _span(words, name)
        if start is None or len(name) < longest:
            continue
        if len(name) > longest:
            longest, found = len(name), {}
        leftover = words[:start] + words[start + len(name) :]
        _ = found.setdefault(
            material.id, (start, Resolved(material, alias, leftover))
        )
    if not found:
        return 0, None
    return longest, _one_or_several(_most_telling(tuple(found.values()), words))


def _with_dropped_letters(
    words: tuple[str, ...],
    materials: Sequence[Material],
    aliases: Sequence[MaterialAlias],
) -> tuple[str, ...]:
    """The words with a dropped letter put back, where that spells a
    stored name of several words: "paper towls" is a paper towel, not
    paper."""
    names = [words_of(m.canonical_name) for m in materials]
    names += [words_of(a.alias) for a in aliases]
    names += [_COFFEE_CUP]
    known = {singular(w) for name in names for w in name}
    for at, word in enumerate(words):
        if len(word) < _MIN_MISSPELLED or singular(word) in known:
            continue
        for name in names:
            for i, meant in enumerate(name):
                start = at - i
                if start < 0 or not _drops_a_letter(word, meant):
                    continue
                said = (*words[:at], meant, *words[at + 1 :])
                if len(name) > 1 and _span(said[start:], name) == 0:
                    return said
    return words


# Shorter words are too often another word: a "meal can" is no metal can.
_MIN_MISSPELLED = 5


def _drops_a_letter(word: str, meant: str) -> bool:
    """Whether the word is the other less one letter, not its first. A letter
    too many is not read this way: a "tube" is no tub."""
    word, meant = singular(word), singular(meant)
    return len(word) + 1 == len(meant) and any(
        meant[:i] + meant[i + 1 :] == word for i in range(1, len(meant))
    )


def _bare_sort(
    words: tuple[str, ...], materials: Sequence[Material]
) -> Ambiguous | None:
    """What a sort of item said alone may be, the plainest names first: a
    "cup" is a plastic cup or a paper coffee cup (D13)."""
    said = {singular(w) for w in words if is_item_word(singular(w))}
    if words[-1:] != ("can",) and "cans" not in words:
        # "Can I recycle this" names no can.
        said -= {"can"}
    at = [i for i, w in enumerate(words) if singular(w) in said]
    if (
        len(said) != 1
        or not (_BEFORE_IT - {"plastic"}).issuperset(words[: at[0]])
        or not (_AFTER_AN_ITEM - {"compostable"}).issuperset(
            w for w in words[at[0] :] if singular(w) not in said
        )
    ):
        return None
    rest = tuple(w for w in words if singular(w) not in said)
    names = {m.id: words_of(m.canonical_name) for m in materials}
    kinds = sorted(
        (
            m
            for m in materials
            if len(names[m.id]) > 1 and singular(names[m.id][-1]) in said
        ),
        key=lambda m: len(names[m.id]),
    )
    # A place that lists only aluminum trays says nothing of a plastic one.
    if len({substance_of(m) for m in kinds}) == 1 or not kinds:
        return None
    return Ambiguous(tuple(kinds[:AMBIGUOUS_CAP]), rest)


def _span(words: tuple[str, ...], name: tuple[str, ...]) -> int | None:
    """Where `name` starts as a run of `words`, plurals alike, or None. A
    substance is met only as written: "glasses" are not glass."""
    if not name:
        return None
    if not _is_substance(" ".join(name)):
        words = tuple(singular(w) for w in words)
        name = tuple(singular(w) for w in name)
    for start in range(len(words) - len(name) + 1):
        if words[start : start + len(name)] == name:
            return start
    return None


def _most_telling(
    matched: tuple[tuple[int, Resolved], ...], words: tuple[str, ...]
) -> tuple[Resolved, ...]:
    """The matches less those another one says better on the same words. In
    order: a material's own name beats an alias of one the words do not
    spell, a child beats the parent sharing its alias, and of two sharing
    an alias the one the words spell wins ("plastic water bottle", a
    plastic bottle). Each step keeps at least one."""

    def own(start: int, r: Resolved) -> bool:
        return _span(words, words_of(r.material.canonical_name)) == start

    def spelled(start: int, r: Resolved) -> bool:
        return _said_at(words, start, _matched_name(r)).issuperset(
            singular(w) for w in words_of(r.material.canonical_name)
        )

    owned = {start for start, r in matched if own(start, r)}
    left = [
        (start, r)
        for start, r in matched
        if start not in owned or own(start, r) or spelled(start, r)
    ]
    parents = {
        (start, r.material.parent_id)
        for start, r in left
        if r.material.parent_id is not None
    }
    left = [(s, r) for s, r in left if (s, r.material.id) not in parents]
    told = {start for start, r in left if spelled(start, r)}
    return tuple(
        r for start, r in left if start not in told or spelled(start, r)
    )


def _said_at(words: tuple[str, ...], start: int, name: str) -> set[str]:
    """The matched words and those said of them: the ones before, back to a
    word that starts another phrase, less any that is negated. "Plastic or
    metal" says both."""
    ends = [i for i, w in enumerate(words[:start]) if w in _JOINING - _BOTH]
    first = ends[-1] + 1 if ends else 0
    # A match by a shortened name spans fewer words than the full name.
    stop = min(start + len(words_of(name)), len(words))
    return {
        singular(words[i])
        for i in range(first, stop)
        if (i == 0 or words[i - 1] not in NEGATIONS)
        and words[i + 1 : i + 2] != ("free",)
    }


def _short_name(name: str) -> tuple[str, ...] | None:
    """The name less a last word that adds nothing: a "plastic clamshell
    container" is a plastic clamshell. None when the word does add."""
    words = words_of(name)
    if len(words) > 1 and words[-1] == "container" and is_container(words[-2]):
        return words[:-1]
    return None


def _one_or_several(matched: tuple[Resolved, ...]) -> NormalizationResult:
    if len(matched) == 1:
        return matched[0]
    matched = matched[:AMBIGUOUS_CAP]
    return Ambiguous(
        candidates=tuple(r.material for r in matched),
        leftover=tuple(
            w
            for w in matched[0].leftover
            if all(w in r.leftover for r in matched)
        ),
    )


def _is_substance(name: str) -> bool:
    kind = kind_of(name)
    return kind.form == kind.made_of


def _matched_name(resolved: Resolved) -> str:
    alias = resolved.alias
    return resolved.material.canonical_name if alias is None else alias.alias


def _made_of_it(words: tuple[str, ...], resolved: Resolved) -> tuple[str, ...]:
    """The words the matched substance may describe: "straw" in "paper
    straw", none in "can I recycle paper" or "paper in a bag"."""
    name = words_of(_matched_name(resolved))
    after = words[(_span(words, name) or 0) + len(name) :]
    stop = (i for i, w in enumerate(after) if w in _JOINING | _ASKING)
    return after[: next(stop, len(after))]


def _of_form(
    words: tuple[str, ...], materials: Sequence[Material], *, longer_than: int
) -> tuple[Material, ...]:
    """The materials whose form the words hold, less what they are made
    of; the longest form, when it is longer than the name already found."""
    longest = longer_than + 1
    found: list[Material] = []
    for material in materials:
        if material.form is None or material.made_of in (None, material.form):
            continue
        form = words_of(material.form)
        if len(form) < longest or _span(words, form) is None:
            continue
        if len(form) > longest:
            longest, found = len(form), []
        found.append(material)
    return tuple(found)


def _closest(
    first: tuple[Material, ...], others: tuple[Material, ...]
) -> tuple[Material, ...]:
    rest = tuple(m for m in others if m not in first)
    return (*first, *rest)[:AMBIGUOUS_CAP]


# In "is paper something I can recycle", "can" is no container.
_ASKING = frozenset({"i", "we", "you", "they", "it", "that", "be", "is"})

_BOTH = frozenset({"and", "or"})

# After these, a name is what another item holds: "vase in newspaper".
_HOLDING = frozenset({"in", "with"})

# Often a part of another item ("a mailer made of bubble wrap"), so only
# these words may come before it.
_OFTEN_A_PART = frozenset({"bubble wrap"})
_BEFORE_IT = _ASKING | frozenset(
    {"a", "about", "are", "can", "clean", "do", "does", "how", "in", "my"}
    | {"of", "old", "or", "plastic", "put", "recycle", "should", "some"}
    | {"the", "this", "throw", "to", "used", "what", "with"}
)

# Words that end what is said of an item: "a metal lid on a jar" says
# nothing of what the jar is made of.
_JOINING = frozenset({"and", "for", "from", "in", "of", "on", "or", "with"})

# What may follow an item in a question, say its state, or say it is waste.
# Any other word may make the name part of another item's.
_AFTER_AN_ITEM = (
    _JOINING
    | _ASKING
    | {"accepted", "allowed", "are", "around", "at", "away", "be", "belong"}
    | {"belongs", "bin", "by", "can", "cart", "clean", "collection"}
    | {"compost", "compostable", "composted", "curbside", "dirty"}
    | {"disposal", "disposed", "do", "does", "dropoff", "drop", "empty"}
    | {"get", "go", "goes", "greasy", "have", "here", "if", "into", "near"}
    | {"now", "off", "old", "out", "outside", "pickup", "please", "recyclable"}
    | {"recycle", "recycled", "recycling", "removal", "scrap", "scraps"}
    | {"should", "still", "supposed", "taken", "that", "this", "thrown"}
    | {"to", "today", "trash", "under", "used", "waste", "wet", "when"}
    | {"where", "will", "without"}
    | {"broken", "crushed", "flattened", "folded", "not", "number", "rinsed"}
    | {"soiled", "torn", "unused", "washed"}
    | {"because", "but", "cannot", "has", "may", "might", "need", "needs"}
    | {"was", "were", "which", "actually", "also", "ok", "okay", "really"}
    | {"burned", "burnt", "dead", "full", "garbage", "landfill"}
)

_COFFEE_CUP = ("coffee", "cup")
# What may be said around a paper coffee cup. A mug is a coffee cup too, so
# any other word ("ceramic", "travel", "broken") leaves which one open (D98).
_BEFORE_A_COFFEE_CUP = (_BEFORE_IT | _AFTER_AN_ITEM | _HOLDING) - {
    "broken",
    "compostable",
    "plastic",
} | frozenset(
    {"away", "cardboard", "disposable", "have", "hot", "iced", "large"}
    | {"medium", "paper", "single", "small", "starbucks", "takeaway"}
    | {"takeout", "throwing", "use", "which"}
)
_AFTER_A_COFFEE_CUP = _BEFORE_A_COFFEE_CUP | {"compostable", "lid", "sleeve"}

# Said of a thing that only looks like the item.
_IMITATING = frozenset({"artificial", "fake", "faux", "imitation"})

# Yard waste by itself or after a listed word; another thing after any
# other: a "hair brush", a "hockey stick", a "bank branch".
_ALSO_ANOTHER_THING = frozenset({"branch", "brush", "stick"})
_OF_A_YARD = frozenset(
    {"backyard", "big", "cut", "dead", "dry", "fallen", "garden", "large"}
    | {"long", "overgrown", "small", "thick", "thin", "tree", "trimmed"}
    | {"yard"}
    | {"apple", "aspen", "cottonwood", "elm", "maple", "oak", "pine", "spruce"}
)

# After a substance, another item that is not made of it: a "paper clip".
_NOT_MADE_OF_IT = frozenset(
    {"cleaner", "clip", "cutter", "glue", "shredder", "stove"}
)


def _paper_if_a_coffee_cup(words: tuple[str, ...]) -> tuple[str, ...]:
    """A "coffee cup" is read as a "paper coffee cup", unless a word may
    make it another (D98)."""
    start = _span(words, _COFFEE_CUP)
    if start is None or "paper" in words or not _is_thrown_out(words, start):
        return words
    return (*words[:start], "paper", *words[start:])


def _is_thrown_out(words: tuple[str, ...], start: int) -> bool:
    before, after = words[:start], words[start + len(_COFFEE_CUP) :]
    return _BEFORE_A_COFFEE_CUP.issuperset(
        before
    ) and _AFTER_A_COFFEE_CUP.issuperset(after)


def _may_be_a_mug(resolved: Resolved, words: tuple[str, ...]) -> bool:
    """Whether the name matched is a coffee cup's without what it is made
    of, and a word may make the item another (D98)."""
    name = _matched_name(resolved)
    cup = " ".join(_COFFEE_CUP)
    if (
        not (name.endswith(cup) or resolved.material.form == cup)
        or kind_of(name).made_of is not None
        or "paper" in words
    ):
        return False
    start = _span(words, _COFFEE_CUP)
    if start is None:
        return not _BEFORE_A_COFFEE_CUP.issuperset(resolved.leftover)
    return not _is_thrown_out(words, start)


def _ends_an_item(words: tuple[str, ...], name: tuple[str, ...]) -> bool:
    """Whether the name is the item, not what another item is for: a
    "newspaper bag" is a bag."""
    start = _span(words, name)
    if start is None:
        return False
    after = words[start + len(name) :]
    return not after or after[0] in _JOINING | _ASKING | {"recyclable"}


def _only_shredded(resolved: Resolved) -> bool:
    """Whether the item is a shredded paper good that no name covers. Plain
    paper is left to its rules, which may be on shredded paper."""
    material = resolved.material
    return (
        "shredded" in resolved.leftover
        and material.made_of == "paper"
        and not _is_substance(material.canonical_name)
    )


def _made_of_another(resolved: Resolved, words: tuple[str, ...]) -> bool:
    """Whether the words right before the matched name say the item is made
    of something else: a rule on plastic straws says nothing of a "paper
    straw" that the alias "straw" matched (D58)."""
    name = words_of(_matched_name(resolved))
    made_of = substance_of(resolved.material)
    form = resolved.material.form
    if form is not None and form in ALWAYS_MADE_OF:
        # The bare form may be what matched; the full name holds it too.
        name = words_of(form)
    start = _span(words, name)
    if made_of is None or start is None:
        return False
    text = " ".join(name)
    if text not in ALWAYS_MADE_OF and kind_of(text).made_of is not None:
        return False
    before = words[:start]
    ends = [i for i, w in enumerate(before) if w in _JOINING]
    said = kind_of(" ".join(before[ends[-1] + 1 if ends else 0 :])).made_of
    return said is not None and not same_substance(said, made_of)


def _names_another_item(resolved: Resolved, words: tuple[str, ...]) -> bool:
    """Whether the words name another item that holds or is made with the
    matched one: a "newspaper bag", an "envelope with bubble wrap". Asked
    only of the names matched without what they are made of."""
    matched = _matched_name(resolved)
    bare = kind_of(matched).form
    if bare not in ALWAYS_MADE_OF:
        return False
    name = words_of(bare)
    start = _span(words, name)
    if start is None:
        return False
    after = words[start + len(name) :]
    if after and is_item_word(singular(after[0])):
        # "Newspaper can be recycled" names no can.
        verb = not after[1:] or after[1] in _ASKING | {"go"}
        return not (after[0] == "can" and verb)
    if bare in _OFTEN_A_PART:
        return not _BEFORE_IT.issuperset(words[:start])
    # "What do I do with bubble wrap" names nothing else.
    return any(
        w in _HOLDING and before != "do"
        for before, w in itertools.pairwise(words[:start])
    )


def _is_part_of_a_name(resolved: Resolved, words: tuple[str, ...]) -> bool:
    """Whether a one-word name is only part of what the item is called: a
    "weed killer" is no weed, a "plastic leaf" no leaf. Asked only of names
    the taxonomy knows no form or substance of; of the others it can tell."""
    name = words_of(_matched_name(resolved))
    if len(name) != 1 or is_item_word(singular(name[0])):
        return False
    if kind_of(name[0]).made_of is not None:
        return False
    start = _span(words, name)
    if start is None:
        return False
    said = kind_of(" ".join(words[:start])).made_of
    if said is not None and substance_of(resolved.material) is None:
        return True
    after = words[start + 1 : start + 2]
    return bool(after) and after[0] not in _AFTER_AN_ITEM


def _is_said_of_another(resolved: Resolved, words: tuple[str, ...]) -> bool:
    """Whether the matched name only describes the item: the last noun is
    what a thing is, so a "plastic bottle opener" is no bottle."""
    matched = _matched_name(resolved)
    name = words_of(matched)
    start = _span(words, name)
    if start is None:
        # Matched by likeness: what follows the last word the match covers.
        rest = tuple(
            itertools.takewhile(
                lambda w: w in resolved.leftover, reversed(words)
            )
        )
        return bool(rest) and _starts_a_noun(rest[-1])
    before, after = words[:start], words[start + len(name) :]
    if not _IMITATING.isdisjoint(before):
        return True
    if singular(matched) in _ALSO_ANOTHER_THING and (
        # A "stick of butter".
        after[:1] == ("of",)
        or not (_BEFORE_IT | _AFTER_AN_ITEM | _OF_A_YARD).issuperset(
            before[-1:]
        )
    ):
        return True
    if _is_substance(matched):
        # "Cardboard box" is an item made of it; a "box cutter" is not.
        made = list(
            itertools.takewhile(lambda w: is_item_word(singular(w)), after)
        )
        if not made:
            return bool(after) and singular(after[0]) in _NOT_MADE_OF_IT
        after = after[len(made) :]
    if not after:
        return False
    if after[0] == "trash" and after[1:2] == ("can",):
        after = after[1:]
    if after[0] == "can":
        # "Paint can be recycled" names no can.
        return not after[1:] or after[1] not in _ASKING | {"go"}
    said = kind_of(after[0]).made_of
    if said is not None:
        # "Soda can aluminum" says what it is made of, last.
        made_of = substance_of(resolved.material)
        return made_of is not None and not same_substance(said, made_of)
    return _starts_a_noun(after[0])


def _starts_a_noun(word: str) -> bool:
    return word not in _AFTER_AN_ITEM and not word.isdigit()


def _children_of(
    resolved: Resolved, materials: Sequence[Material]
) -> NormalizationResult:
    """A parent material's children among `materials` are its
    candidates; a material with none stays resolved (AC-29)."""
    children = tuple(
        m for m in materials if m.parent_id == resolved.material.id
    )
    if len(children) > 1:
        return Ambiguous(
            candidates=children[:AMBIGUOUS_CAP],
            leftover=resolved.leftover,
            named=resolved,
            kinds=children,
        )
    if children:
        return Resolved(
            children[0],
            resolved.alias,
            resolved.leftover,
            only_kind_of=resolved.material,
        )
    return resolved


# ---------------------------------------------------------------------------
# MaterialNormalizer domain service interface
# ---------------------------------------------------------------------------


class MaterialNormalizer(Protocol):
    """Domain service interface for material normalization.

    Returns one of the three NormalizationResult variants:
    Resolved | Ambiguous | Uncertain. Implementations must always
    produce a variant; there is no None return.
    """

    def normalize(
        self, query_text: str, place: JurisdictionId
    ) -> NormalizationResult: ...
