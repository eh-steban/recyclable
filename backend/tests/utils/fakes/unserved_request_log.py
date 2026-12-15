"""An in-memory UnservedRequestLog holding what the lookup records."""

from typing import final

from src.domain.retrieval.unserved_request import UnservedRequest


@final
class MemUnservedRequestLog:
    def __init__(self) -> None:
        self.records: list[UnservedRequest] = []

    def record(self, request: UnservedRequest, /) -> None:
        self.records.append(request)
