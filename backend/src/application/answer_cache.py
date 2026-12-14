"""AnswerCache: lookups kept for repeat requests, for one store state.

Each entry is tagged with the fingerprint of everything an answer reads
and the side of the phase-in today is on; a lookup with another tag
empties the cache, so a cached answer is never staler than a fresh one
(TR-20, D26, INV-AUTH-002).
"""

import dataclasses
import threading
from dataclasses import dataclass

from src.domain.retrieval.layered_answer import ItemLookup

# Enough for every distinct request a day of traffic repeats; the oldest
# entry goes first past it.
_MAX_ENTRIES = 1024


@dataclass(frozen=True, slots=True)
class CacheTag:
    fingerprint: str
    from_phase_in: bool


type _Request = tuple[str, str]


def _normalized(item: str, location: str) -> _Request:
    """Case and spacing are ignored, as the item and location are read."""
    return (
        " ".join(item.casefold().split()),
        " ".join(location.casefold().split()),
    )


class AnswerCache:
    def __init__(self, max_entries: int = _MAX_ENTRIES) -> None:
        self._max_entries: int = max_entries
        self._tag: CacheTag | None = None
        self._entries: dict[_Request, ItemLookup] = {}
        self._lock: threading.Lock = threading.Lock()

    def get(self, item: str, location: str, tag: CacheTag) -> ItemLookup | None:
        """The cached lookup for the request, reading the item as given;
        None, and the cache emptied, when `tag` is not the entries' tag."""
        with self._lock:
            if tag != self._tag:
                self._entries.clear()
                self._tag = tag
                return None
            cached = self._entries.get(_normalized(item, location))
        if cached is None:
            return None
        return dataclasses.replace(
            cached, reading=dataclasses.replace(cached.reading, item=item)
        )

    def put(
        self, item: str, location: str, tag: CacheTag, lookup: ItemLookup
    ) -> None:
        """Keep `lookup`, unless the cache has moved on to another tag."""
        with self._lock:
            if tag != self._tag:
                return
            if len(self._entries) >= self._max_entries:
                del self._entries[next(iter(self._entries))]
            self._entries[_normalized(item, location)] = lookup
