"""A fake ExtractionLLM, and the Denver page's expected extraction.

`denver_page_extraction` renders the extraction eval set's cases for
Denver's accepted-items page as the model's output would carry them:
each expected quote is the rule's source wording, and its stated
support is that quote lower-cased with its closing stop toggled: a
rewording, as a model's would be, close enough that anchoring finds the
quote again.
"""

from typing import final

from src.domain.ingestion.extraction_llm import (
    DemandRequest,
    ExtractedAlias,
    ExtractedParent,
    ExtractedRule,
    Extraction,
    ExtractionRequest,
    MissMaterial,
    disposition_from_word,
)
from src.domain.ingestion.model_choice import OPUS_MODEL_ID
from src.domain.knowledge_base.rule import AcceptedStatus
from tests.regression.extraction_set import (
    ExpectedRule,
    ExtractionSet,
    load_extraction_set,
)

DENVER_PAGE = (
    "https://www.denvergov.org/My-Property/Recycle-Compost-Trash/Recycle/"
    + "Accepted-for-Recycling"
)


def _reworded(quote: str) -> str:
    lowered = quote.lower()
    return lowered[:-1] if lowered.endswith(".") else f"{lowered}."


def _rule(expected: ExpectedRule) -> ExtractedRule:
    quote = expected.quote or ""
    return ExtractedRule(
        material=expected.material or "",
        source_wording=quote,
        stated_support=_reworded(quote),
        accepted_status=AcceptedStatus(expected.accepted_status or "unknown"),
        disposition=disposition_from_word(expected.disposition or "unknown"),
        steps=expected.preparation,
        effective_from=expected.effective_from,
        qualifier=expected.qualifier,
    )


def _parents(extraction_set: ExtractionSet, url: str) -> list[ExtractedParent]:
    children: dict[str, list[str]] = {}
    for alias in extraction_set.aliases:
        if alias.source != url or alias.case_type != "alias_parent":
            continue
        names = children.setdefault(alias.material or "", [])
        names.extend(c for c in alias.children if c not in names)
    return [
        ExtractedParent(name=name, children=tuple(kids))
        for name, kids in children.items()
    ]


def source_extraction(url: str) -> Extraction:
    """The eval set's expected output for one source, as an Extraction."""
    extraction_set = load_extraction_set()
    catch_all = next(
        (c.quote for c in extraction_set.catch_alls if c.source == url), None
    )
    return Extraction(
        rules=tuple(_rule(r) for r in extraction_set.rules if r.source == url),
        aliases=tuple(
            ExtractedAlias(
                material=a.material or "",
                alias=a.alias or "",
                reason=f"People call a {a.material} a {a.alias}.",
            )
            for a in extraction_set.aliases
            if a.source == url
        ),
        parents=tuple(_parents(extraction_set, url)),
        catch_all=catch_all,
    )


def denver_page_extraction() -> Extraction:
    return source_extraction(DENVER_PAGE)


@final
class FakeExtractionLLM:
    """Records each request; returns its extraction or raises its error."""

    def __init__(
        self,
        extraction: Extraction | None = None,
        *,
        error: Exception | None = None,
        model_id: str = OPUS_MODEL_ID,
        prompt_version: str = "extract_rules_v1",
        namings: tuple[MissMaterial, ...] = (),
    ) -> None:
        self._extraction = extraction
        self._error = error
        self._model_id = model_id
        self._prompt_version = prompt_version
        self._namings = namings
        self.requests: list[ExtractionRequest] = []
        self.demand_requests: list[DemandRequest] = []

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def prompt_version(self) -> str:
        return self._prompt_version

    @property
    def demand_prompt_version(self) -> str:
        return "name_materials_v1"

    def name_materials(
        self, request: DemandRequest
    ) -> tuple[MissMaterial, ...]:
        self.demand_requests.append(request)
        if self._error is not None:
            raise self._error
        return self._namings

    def extract(self, request: ExtractionRequest) -> Extraction:
        self.requests.append(request)
        if self._error is not None:
            raise self._error
        if self._extraction is None:
            raise AssertionError("FakeExtractionLLM has no extraction")
        return self._extraction
