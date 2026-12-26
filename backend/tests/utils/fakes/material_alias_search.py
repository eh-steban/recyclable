"""In-memory implementation of MaterialAliasSearch for tests."""

from collections.abc import Mapping

from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import MaterialId

type _Rows = list[tuple[MaterialId, float]]


def _check(rows: _Rows) -> None:
    seen: set[MaterialId] = set()
    for mat_id, _ in rows:
        assert mat_id not in seen, (
            f"MemMaterialAliasSearch: duplicate MaterialId {mat_id!r} in "
            "preset rows -- the port contract requires one row per "
            "material (pre-collapsed to max similarity)."
        )
        seen.add(mat_id)


class MemMaterialAliasSearch:
    """Preset-list-backed MaterialAliasSearch satisfying the domain Protocol.

    Constructed with a preset list of (MaterialId, float) pairs representing
    per-material max trigram similarity scores, already ordered descending
    and filtered to similarity > 0; `by_place`, when given, holds the rows a
    search on that place returns instead.

    Honors the MaterialAliasSearch contract:
    - Results are ordered by max_sim descending.
    - Only materials with similarity > 0 are included.
    - Multiple aliases for the same material are pre-collapsed to their
      max similarity (the caller constructs the list that way).

    The constructor asserts there are no duplicate MaterialId values in
    the preset rows. The port contract is per-material-collapsed; a
    mis-built test that passes duplicate rows would silently violate it.
    """

    _rows: _Rows
    _by_place: Mapping[JurisdictionId, _Rows]

    def __init__(
        self,
        rows: _Rows,
        by_place: Mapping[JurisdictionId, _Rows] | None = None,
    ) -> None:
        for preset in (rows, *(by_place or {}).values()):
            _check(preset)
        self._rows = rows
        self._by_place = by_place or {}

    def search(
        self,
        query_text: str,  # noqa: ARG002
        place: JurisdictionId | None = None,
    ) -> _Rows:
        """Return the preset rows regardless of query_text."""
        if place is not None and place in self._by_place:
            return list(self._by_place[place])
        return list(self._rows)
