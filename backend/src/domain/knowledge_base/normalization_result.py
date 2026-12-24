"""NormalizationResult sum type.

The output of `MaterialNormalizer.normalize()`. Three variants:

- `Resolved(material)` -- one confident match.
- `Ambiguous(candidates)` -- multiple close candidates; the input
  could plausibly refer to any of them.
- `Uncertain` -- no confident classification, with the closest
  materials.

Lives in `knowledge_base/` with its producer (`MaterialNormalizer`)
rather than in `retrieval/` to keep the module dependency direction
acyclic: `retrieval/` already imports from `knowledge_base/`, so the
result type must not flow the other way.
"""

from dataclasses import dataclass, field

from src.domain.knowledge_base.material import Material, MaterialAlias


@dataclass(frozen=True, slots=True)
class Resolved:
    """One confident match.

    `alias` is the alias the text matched, None when the material's own
    name matched; `leftover` is the text's words the matched name does not
    cover.
    """

    material: Material
    alias: MaterialAlias | None = None
    leftover: tuple[str, ...] = ()
    # The class the text names, when this is its only kind.
    only_kind_of: Material | None = None


@dataclass(frozen=True, slots=True)
class Ambiguous:
    """Multiple close candidate materials, and the text's words none of
    their names covers.

    When the text names a class of materials, `named` is that class and
    `kinds` all its materials, which `candidates` may cut short.

    Raises ValueError if fewer than two candidates are supplied --
    Ambiguous by definition is plural.
    """

    candidates: tuple[Material, ...] = field(default_factory=tuple)
    leftover: tuple[str, ...] = ()
    named: Resolved | None = None
    kinds: tuple[Material, ...] = ()

    def __post_init__(self) -> None:
        count = len(self.candidates)
        if count < 2:  # noqa: PLR2004
            raise ValueError(
                f"Ambiguous requires at least 2 candidates; got {count}"
            )


@dataclass(frozen=True, slots=True)
class Uncertain:
    """No confident classification; `closest` holds the most similar
    materials, most similar first (AC-31)."""

    closest: tuple[Material, ...] = ()


#: The NormalizationResult sum type.
NormalizationResult = Resolved | Ambiguous | Uncertain
