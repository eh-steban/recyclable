"""MaterialNormalizer -- domain service interface, its port, and constants.

The NormalizationResult sum type lives in normalization_result.py in this
same module to keep the dependency direction acyclic (retrieval/ imports
from knowledge_base/ but not the reverse).

No model reads the text (D14): a name or alias the text contains
matches first, then trigram similarity. A material whose form alone the
text holds ("straw" for a paper straw) is only ever offered as closest:
the form does not say what the item is made of (D62).
"""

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
    kind_of,
    same_substance,
    singular,
)
from src.domain.knowledge_base.words import uncovered_words, words_of

logger = logging.getLogger(__name__)

# Minimum pg_trgm similarity() for the top material to be trusted at all.
# Below this value the text is a miss, answered with the closest materials.
TRIGRAM_SIMILARITY_THRESHOLD: float = 0.6
# Minimum margin the top material must lead the second-best distinct
# material by to be Resolved rather than Ambiguous.
TRIGRAM_SIMILARITY_GAP: float = 0.15

# Maximum number of Ambiguous candidates, or closest materials, to surface.
_AMBIGUOUS_CAP = 5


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
        words = words_of(query_text)
        length, result = self._contained(words, materials)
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

    def _contained(
        self, words: tuple[str, ...], materials: Sequence[Material]
    ) -> tuple[int, NormalizationResult | None]:
        """The materials whose name or alias the words hold, the longest
        name winning, and its length; None when the words hold none."""
        by_id = {m.id: m for m in materials}
        names: list[tuple[Material, MaterialAlias | None, tuple[str, ...]]] = [
            (m, None, words_of(m.canonical_name)) for m in materials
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
            for a in self._material_lookup.find_aliases_of(list(by_id))
            if a.material_id in by_id
        ]
        longest = 0
        found: dict[MaterialId, Resolved] = {}
        for material, alias, name in names:
            start = _span(words, name)
            if start is None or len(name) < longest:
                continue
            if len(name) > longest:
                longest, found = len(name), {}
            leftover = words[:start] + words[start + len(name) :]
            _ = found.setdefault(
                material.id, Resolved(material, alias, leftover)
            )
        if not found:
            return 0, None
        return longest, _one_or_several(tuple(found.values()))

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
            for mat_id, _ in per_material_scores[:_AMBIGUOUS_CAP]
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
        for mat_id, _ in per_material_scores[:_AMBIGUOUS_CAP]:
            mat = self._material_lookup.find_by_id(mat_id)
            if mat is None:
                logger.error(
                    "MaterialNormalizer trigram orphaned alias: "
                    "material_id=%s has alias rows but no material row",  # pyright: ignore[reportImplicitStringConcatenation]
                    mat_id,
                )
                continue
            candidates.append(mat)

        best = [
            spelled
            for m in candidates
            if (spelled := self._best_name(words, m)) is not None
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
            if not uncovered_words(words_of(name), words)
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


def _one_or_several(matched: tuple[Resolved, ...]) -> NormalizationResult:
    if len(matched) == 1:
        return matched[0]
    matched = matched[:_AMBIGUOUS_CAP]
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
    return (*first, *rest)[:_AMBIGUOUS_CAP]


# In "is paper something I can recycle", "can" is no container.
_ASKING = frozenset({"i", "we", "you", "they", "it", "that", "be", "is"})

# Words that end what is said of an item: "a metal lid on a jar" says
# nothing of what the jar is made of.
_JOINING = frozenset({"and", "for", "from", "in", "of", "on", "or", "with"})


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
    made_of = resolved.material.made_of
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
            candidates=children[:_AMBIGUOUS_CAP], leftover=resolved.leftover
        )
    if children:
        return Resolved(children[0], resolved.alias, resolved.leftover)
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
