"""ListedItems: which of a list of everyday items a place's lookup misses."""

import pytest

from src.application.listed_items import ListedItems, PlaceNotSettledError
from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layered_answer import (
    ItemLookup,
    PlaceCandidates,
    Reading,
)


def _refused(reason: NoEvaluationReason) -> ItemLookup:
    return ItemLookup(Reading("item"), NoEvaluation(reason=reason))


def test_an_item_no_material_matches_is_a_miss_once() -> None:
    asked: list[tuple[str, str]] = []

    def look_up(item: str, location: str) -> ItemLookup:
        asked.append((item, location))
        return _refused(NoEvaluationReason.UNCERTAIN_MATERIAL)

    log = ListedItems(["banana peel", "banana peel"], "Denver", look_up)

    [miss] = log.misses()
    assert miss.item == "banana peel"
    assert asked == [("banana peel", "Denver")]


@pytest.mark.parametrize(
    "reason",
    [
        NoEvaluationReason.UNCOVERED_QUALIFIER,
        NoEvaluationReason.NO_EVIDENCE,
    ],
)
def test_a_refusal_for_another_reason_is_no_miss(
    reason: NoEvaluationReason,
) -> None:
    log = ListedItems(["wet box"], "Denver", lambda _i, _l: _refused(reason))

    assert log.misses() == []


@pytest.mark.parametrize(
    "outcome",
    [
        NoEvaluation(reason=NoEvaluationReason.OUT_OF_JURISDICTION),
        PlaceCandidates(places=()),
    ],
)
def test_a_place_that_is_not_one_covered_place_is_an_error(
    outcome: NoEvaluation | PlaceCandidates,
) -> None:
    log = ListedItems(
        ["box"], "Denvr", lambda _i, _l: ItemLookup(Reading("box"), outcome)
    )

    with pytest.raises(PlaceNotSettledError, match="Denvr"):
        _ = log.misses()
