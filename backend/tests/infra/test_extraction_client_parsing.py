"""The extraction adapter parses the model's JSON into proposals only."""

import json
from datetime import date

import pytest

from src.domain.ingestion.extraction_llm import (
    ExtractedAlias,
    ExtractedParent,
    ExtractionError,
    ExtractionRequest,
)
from src.domain.ingestion.model_choice import OPUS_MODEL_ID
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition
from src.infra.external.extraction_client import (
    AnthropicExtractionClient,
    ModelCall,
)

_REQUEST = ExtractionRequest(
    place="City and County of Denver, Colorado",
    layer=SourceLayer.LOCAL,
    source_text="Tin and steel cans, like soup, fruit, vegetable, and pet food",
)


def _reply(**overrides: object) -> dict[str, object]:
    reply: dict[str, object] = {
        "rules": [
            {
                "material": "steel can",
                "qualifier": None,
                "source_wording": "Tin and steel cans, like soup, fruit,"
                + " vegetable, and pet food cans",
                "stated_support": "Denver takes tin and steel cans.",
                "accepted_status": "accepted",
                "disposition": "recycling",
                "steps": [
                    "All items should be empty and free of food residue."
                ],
                "effective_from": "2027-01-01",
            }
        ],
        "aliases": [
            {
                "alias": "tin can",
                "material": "steel can",
                "reason": "Tin cans are tin-plated steel.",
            }
        ],
        "parent_materials": [
            {"name": "metal can", "children": ["aluminum can", "steel can"]}
        ],
        "catch_all": {
            "stated_support": "Unlisted items do not go in the recycling."
        },
    }
    reply.update(overrides)
    return reply


def _client(text: str) -> AnthropicExtractionClient:
    def complete(_call: ModelCall) -> str:
        return text

    return AnthropicExtractionClient(model_id=OPUS_MODEL_ID, complete=complete)


def test_a_reply_parses_into_rules_aliases_parents_and_the_catch_all() -> None:
    extraction = _client(json.dumps(_reply())).extract(_REQUEST)

    [rule] = extraction.rules
    assert rule.material == "steel can"
    assert rule.qualifier is None
    assert rule.source_wording.startswith("Tin and steel cans")
    assert rule.stated_support == "Denver takes tin and steel cans."
    assert rule.accepted_status is AcceptedStatus.ACCEPTED
    assert rule.disposition is Disposition.CURBSIDE_RECYCLE
    assert rule.steps == (
        "All items should be empty and free of food residue.",
    )
    assert rule.effective_from == date(2027, 1, 1)
    assert extraction.aliases == (
        ExtractedAlias(
            material="steel can",
            alias="tin can",
            reason="Tin cans are tin-plated steel.",
        ),
    )
    assert extraction.parents == (
        ExtractedParent(
            name="metal can", children=("aluminum can", "steel can")
        ),
    )
    assert extraction.catch_all == "Unlisted items do not go in the recycling."


def test_a_reply_wrapped_in_a_json_fence_parses() -> None:
    text = "```json\n" + json.dumps(_reply()) + "\n```\nDone."

    extraction = _client(text).extract(_REQUEST)

    assert [rule.material for rule in extraction.rules] == ["steel can"]


def test_a_reply_with_no_catch_all_proposes_none() -> None:
    extraction = _client(json.dumps(_reply(catch_all=None))).extract(_REQUEST)

    assert extraction.catch_all is None


def test_d5_words_map_to_the_code_dispositions() -> None:
    payload = _reply(
        rules=[
            {
                "material": "propane tank",
                "source_wording": "Propane and other metal tanks",
                "stated_support": "Tanks are not accepted.",
                "accepted_status": "rejected",
                "disposition": "unknown",
                "steps": list[str](),
            },
            {
                "material": "glass jar",
                "source_wording": "Glass jars",
                "stated_support": "Glass jars are accepted.",
                "accepted_status": "accepted",
                "disposition": "drop-off",
            },
        ]
    )

    extraction = _client(json.dumps(payload)).extract(_REQUEST)

    assert [r.disposition for r in extraction.rules] == [
        Disposition.UNKNOWN,
        Disposition.DROPOFF,
    ]
    assert extraction.rules[1].steps == ()
    assert extraction.rules[1].effective_from is None


@pytest.mark.parametrize(
    "text",
    [
        "I could not read the page.",
        json.dumps({"rules": "none"}),
        json.dumps(_reply(rules=[{"material": "steel can"}])),
        json.dumps(
            _reply(
                rules=[
                    {
                        "material": "steel can",
                        "source_wording": "Tin and steel cans",
                        "stated_support": "Accepted.",
                        "accepted_status": "accepted",
                        "disposition": "curbside",
                    }
                ]
            )
        ),
        json.dumps(
            _reply(
                rules=[
                    {
                        "material": "  ",
                        "source_wording": "Tin and steel cans",
                        "stated_support": "Accepted.",
                        "accepted_status": "accepted",
                        "disposition": "recycling",
                    }
                ]
            )
        ),
        json.dumps(
            _reply(
                parent_materials=[
                    {"name": "metal can", "children": list[str]()}
                ]
            )
        ),
    ],
    ids=[
        "prose",
        "wrong-shape",
        "missing-fields",
        "unknown-disposition",
        "blank-material",
        "childless-parent",
    ],
)
def test_an_unusable_reply_is_an_extraction_error(text: str) -> None:
    with pytest.raises(ExtractionError):
        _ = _client(text).extract(_REQUEST)
