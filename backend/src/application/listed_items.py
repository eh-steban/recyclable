"""ListedItems: a list of everyday items, read as the searches of one place.

Stands in for the unserved-search log before people have searched: only the
items the place's lookup matches to no material are misses.
"""

from collections.abc import Callable, Sequence

from src.domain.ingestion.unserved_search_log import UnservedSearch
from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layered_answer import ItemLookup, PlaceCandidates


class PlaceNotSettledError(ValueError):
    """The place names no covered place, or more than one."""


class ListedItems:
    def __init__(
        self,
        items: Sequence[str],
        location: str,
        look_up: Callable[[str, str], ItemLookup],
    ) -> None:
        self._items: Sequence[str] = items
        self._location: str = location
        self._look_up: Callable[[str, str], ItemLookup] = look_up

    def misses(self) -> list[UnservedSearch]:
        return [
            UnservedSearch(item=item, reason=reason)
            for item in dict.fromkeys(self._items)
            if (reason := self._missed(item)) is not None
        ]

    def _missed(self, item: str) -> str | None:
        outcome = self._look_up(item, self._location).outcome
        if isinstance(outcome, PlaceCandidates) or (
            isinstance(outcome, NoEvaluation)
            and outcome.reason is NoEvaluationReason.OUT_OF_JURISDICTION
        ):
            raise PlaceNotSettledError(
                f"{self._location!r} is not one covered place"
            )
        if (
            isinstance(outcome, NoEvaluation)
            and outcome.reason is NoEvaluationReason.UNCERTAIN_MATERIAL
        ):
            return outcome.reason.value
        return None
