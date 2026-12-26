"""UnservedSearchLog read port: searches that found no material (D35).

The log is built by `03-request-response` Story 8; ingestion only reads
its misses to propose aliases from demand. TR-21: a miss is its item text
and the reason it went unserved; the port exposes no location and no
write.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class UnservedSearch:
    item: str
    reason: str


class UnservedSearchLog(Protocol):
    def misses(self) -> list[UnservedSearch]: ...
