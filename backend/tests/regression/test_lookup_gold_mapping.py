"""Offline tests of the `check_item`-to-SystemAnswer mapping."""

import datetime

from src.domain.retrieval.location_resolver import PlaceDirectory
from tests.regression.gold_scoring import SystemLayer
from tests.regression.lookup_gold import map_check_item

DIRECTORY = PlaceDirectory.of([("80202", "Denver"), ("80302", "Boulder")])
_DENVER_URL = "https://www.denvergov.org/recycle"
_STATE_URL = "https://cdphe.colorado.gov/list"
_DENVER = {"name": "City and County of Denver", "slug": "denver-co-us"}


def _reading(
    material: str | None = None, qualifiers: list[str] | None = None
) -> dict[str, object]:
    layers = (
        []
        if material is None
        else [
            {
                "layer": "local",
                "material": {"name": material, "slug": "m"},
                "alias": None,
            }
        ]
    )
    return {
        "item": "glass jar",
        "layers": layers,
        "qualifiers": qualifiers or [],
        "unrecognized": [],
    }


def _layer(layer: str, url: str, quote: str) -> dict[str, object]:
    return {
        "layer": layer,
        "place": _DENVER,
        "material": {"name": "glass jar", "slug": "glass-jar"},
        "status": "accepted",
        "quote": quote,
        "source": {"title": "Guide", "url": url},
        "date_label": "verified_on",
        "date": "2026-12-02",
        "catch_all": False,
        "action": None,
    }


def _answer(
    status: str = "accepted",
    deciding_layer: str | None = "local",
    action: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "kind": "answer",
        "place": _DENVER,
        "status": status,
        "deciding_layer": deciding_layer,
        "layers": [
            _layer("local", _DENVER_URL, "Glass jars"),
            _layer("state", _STATE_URL, "Glass containers"),
        ],
        "action": action,
        "notes": [{"code": "hauler_may_differ"}],
        "changed": None,
        "reading": _reading("glass jar", ["clean"]),
    }


def test_answer_response_maps_status_layers_and_action() -> None:
    content = _answer(
        action={
            "disposition": "recycling",
            "preparation_steps": ["Rinse"],
            "step_sources": [],
        }
    )

    answer = map_check_item(content, location="Denver", directory=DIRECTORY)

    assert answer is not None
    assert answer.refused is False
    assert answer.accepted_status == "accepted"
    assert answer.deciding_layer == "local"
    assert answer.layers == (
        SystemLayer(
            layer="local",
            quote="Glass jars",
            source=_DENVER_URL,
            date_label="verified_on",
            date=datetime.date(2026, 12, 2),
        ),
        SystemLayer(
            layer="state",
            quote="Glass containers",
            source=_STATE_URL,
            date_label="verified_on",
            date=datetime.date(2026, 12, 2),
        ),
    )
    assert answer.action_text == "recycling Rinse"
    assert answer.do_not_text is None
    assert answer.material == "glass jar"
    assert answer.qualifier == "clean"
    assert answer.place == "Denver"


def test_answer_for_another_place_than_asked_names_that_place() -> None:
    answer = map_check_item(_answer(), location="Boulder", directory=DIRECTORY)

    assert answer is not None
    assert answer.place == "City and County of Denver"


def test_negated_step_maps_only_to_do_not_text() -> None:
    content = _answer(
        action={
            "disposition": "recycling",
            "preparation_steps": ["Rinse the jar", "Do not bag recyclables"],
            "step_sources": [],
        }
    )

    answer = map_check_item(content, location="Denver", directory=DIRECTORY)

    assert answer is not None
    assert answer.action_text is not None
    assert "Rinse the jar" in answer.action_text
    assert "recycling" in answer.action_text
    assert "bag" not in answer.action_text
    assert answer.do_not_text == "Do not bag recyclables"


def test_not_confirmed_maps_to_an_answer_with_no_deciding_layer() -> None:
    content = _answer(status="not_confirmed", deciding_layer=None)

    answer = map_check_item(content, location="Denver", directory=DIRECTORY)

    assert answer is not None
    assert answer.refused is False
    assert answer.accepted_status == "not_confirmed"
    assert answer.deciding_layer is None
    assert answer.action_text is None
    assert answer.do_not_text is None


def test_not_found_response_maps_to_refusal() -> None:
    content = {
        "kind": "not_found",
        "reading": _reading(),
        "closest": ["glass jar"],
    }

    answer = map_check_item(content, location="Denver", directory=DIRECTORY)

    assert answer is not None
    assert answer.refused is True
    assert answer.accepted_status is None
    assert answer.layers == ()


def test_refusal_response_maps_to_refusal() -> None:
    content = {
        "kind": "refusal",
        "reason": "out_of_jurisdiction",
        "reading": _reading(),
    }

    answer = map_check_item(content, location="Austin, TX", directory=DIRECTORY)

    assert answer is not None
    assert answer.refused is True


def test_candidate_responses_map_to_no_answer() -> None:
    place_candidates: dict[str, object] = {
        "kind": "place_candidates",
        "reason": "ambiguous_place",
        "reading": _reading(),
        "places": [_DENVER],
    }
    candidates: dict[str, object] = {
        "kind": "candidates",
        "place": _DENVER,
        "reading": _reading(),
        "candidates": [],
    }

    for content in (place_candidates, candidates):
        assert (
            map_check_item(content, location="80012", directory=DIRECTORY)
            is None
        )
