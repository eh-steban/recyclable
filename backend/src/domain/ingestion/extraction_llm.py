"""ExtractionLLM port: a source's text in, proposed rules and aliases out.

INV-LLM-008: a request names the place by its display name and carries no
identifier. INV-LLM-003: an extraction is only ever turned into proposals.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Final, Protocol

from src.domain.exceptions import DomainError
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.ingestion.unserved_search_log import UnservedSearch
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition

# D5's six words, and D42's `unknown`, as the code's dispositions.
DISPOSITION_WORDS: Final[Mapping[str, Disposition]] = {
    "recycling": Disposition.CURBSIDE_RECYCLE,
    "compost": Disposition.COMPOST,
    "trash": Disposition.LANDFILL,
    "drop-off": Disposition.DROPOFF,
    "hazardous waste": Disposition.HAZARDOUS_WASTE,
    "donation": Disposition.DONATE,
    "unknown": Disposition.UNKNOWN,
}


NOTE_COVERS_PAGE: Final = "page"


class StepKind(StrEnum):
    """What a step or note tells people (D58)."""

    PREPARE = "prepare"
    # What may stay on the item: "Staples are accepted" on paper.
    ALLOWED = "allowed"
    # The size or condition past which the item is not taken.
    LIMIT = "limit"


def disposition_from_word(word: str) -> Disposition:
    try:
        return DISPOSITION_WORDS[word]
    except KeyError:
        raise ValueError(f"unknown disposition word: {word!r}") from None


def place_display_name(place_name: str, region: str) -> str:
    return f"{place_name}, {region}"


class ExtractionError(DomainError):
    """The model's reply could not be turned into an extraction."""


@dataclass(frozen=True, slots=True)
class StoredMaterial:
    """A material already stored, as the model is shown it (D36)."""

    slug: str
    name: str


@dataclass(frozen=True, slots=True)
class ExtractionRequest:
    place: str
    layer: SourceLayer
    source_text: str
    # The stored materials a rule may be linked to, by slug (D36).
    materials: tuple[StoredMaterial, ...] = ()


def _require(value: str, name: str) -> None:
    if not value.strip():
        raise ValueError(f"{name} must be non-empty")


@dataclass(frozen=True, slots=True)
class ExtractedRule:
    """One rule as the model read it, before anchoring finds its quote.

    `source_wording` is the source's own line; `stated_support` is the
    model's statement of what in the source supports the rule, and each
    step is likewise the model's statement of that step's support.
    """

    material: str
    source_wording: str
    stated_support: str
    accepted_status: AcceptedStatus
    disposition: Disposition
    steps: tuple[str, ...] = field(default_factory=tuple)
    effective_from: date | None = None
    qualifier: str | None = None
    # The slug of the stored material the rule is about, if any (D36).
    material_slug: str | None = None

    def __post_init__(self) -> None:
        _require(self.material, "material")
        _require(self.source_wording, "source_wording")
        _require(self.stated_support, "stated_support")


@dataclass(frozen=True, slots=True)
class ExtractedAlias:
    material: str
    alias: str
    reason: str

    def __post_init__(self) -> None:
        _require(self.material, "material")
        _require(self.alias, "alias")
        _require(self.reason, "reason")


@dataclass(frozen=True, slots=True)
class ExtractedParent:
    """A parent material and the materials an ambiguous alias spans (D29)."""

    name: str
    children: tuple[str, ...]

    def __post_init__(self) -> None:
        _require(self.name, "name")
        if not self.children:
            raise ValueError(f"parent {self.name!r} must name its children")


@dataclass(frozen=True, slots=True)
class ExtractedNote:
    """A line covering a section or the whole page, listed once (D52).

    `covers` is NOTE_COVERS_PAGE or the heading of the section it covers;
    `materials`, when given, narrows it to the rules on those materials,
    each a material or a class of them ("plastic container").
    """

    wording: str
    covers: str
    materials: tuple[str, ...] = ()
    kind: StepKind = StepKind.PREPARE

    def __post_init__(self) -> None:
        _require(self.wording, "wording")
        _require(self.covers, "covers")


@dataclass(frozen=True, slots=True)
class Extraction:
    rules: tuple[ExtractedRule, ...]
    aliases: tuple[ExtractedAlias, ...]
    parents: tuple[ExtractedParent, ...]
    # The stated support for the source's catch-all line (D31), if any.
    catch_all: str | None
    notes: tuple[ExtractedNote, ...] = ()


@dataclass(frozen=True, slots=True)
class DemandRequest:
    """Searches that found nothing, and the materials they may name."""

    misses: tuple[UnservedSearch, ...]
    materials: tuple[StoredMaterial, ...]


@dataclass(frozen=True, slots=True)
class MissMaterial:
    """The stored material a miss names, by slug, or none, and why."""

    miss: str
    material_slug: str | None
    reason: str

    def __post_init__(self) -> None:
        _require(self.miss, "miss")
        _require(self.reason, "reason")


class ExtractionLLM(Protocol):
    @property
    def model_id(self) -> str: ...

    @property
    def prompt_version(self) -> str: ...

    @property
    def demand_prompt_version(self) -> str: ...

    def extract(self, request: ExtractionRequest) -> Extraction:
        """Raises ExtractionError when the model's reply is unusable."""
        ...

    def name_materials(
        self, request: DemandRequest
    ) -> tuple[MissMaterial, ...]:
        """Which shown material each miss names, if any (AC-96).

        Raises ExtractionError when the reply is unusable or names a
        material it was not shown.
        """
        ...
