"""The extraction port's request: the place's display name, never an id."""

import pytest

from src.domain.ingestion.extraction_llm import (
    ExtractionRequest,
    StoredMaterial,
    disposition_from_word,
    place_display_name,
)
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.knowledge_base.rule import Disposition


def test_the_display_name_joins_the_place_to_its_region() -> None:
    assert (
        place_display_name("City and County of Denver", "Colorado")
        == "City and County of Denver, Colorado"
    )


def test_the_request_holds_no_identifier_field() -> None:
    request = ExtractionRequest(
        place="City and County of Denver, Colorado",
        layer=SourceLayer.LOCAL,
        source_text="Aluminum beverage cans",
    )

    assert set(ExtractionRequest.__dataclass_fields__) == {
        "place",
        "layer",
        "source_text",
        "materials",
    }
    # A stored material is shown by its slug and name, never its id.
    assert set(StoredMaterial.__dataclass_fields__) == {"slug", "name"}
    assert request.place == "City and County of Denver, Colorado"


@pytest.mark.parametrize(
    ("word", "disposition"),
    [
        ("recycling", Disposition.CURBSIDE_RECYCLE),
        ("compost", Disposition.COMPOST),
        ("trash", Disposition.LANDFILL),
        ("drop-off", Disposition.DROPOFF),
        ("hazardous waste", Disposition.HAZARDOUS_WASTE),
        ("donation", Disposition.DONATE),
        ("unknown", Disposition.UNKNOWN),
    ],
)
def test_d5_words_map_to_dispositions(
    word: str, disposition: Disposition
) -> None:
    assert disposition_from_word(word) is disposition


def test_an_unknown_disposition_word_is_refused() -> None:
    with pytest.raises(ValueError, match="disposition"):
        _ = disposition_from_word("curbside")
