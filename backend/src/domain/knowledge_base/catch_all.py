"""CatchAllLine: a source's approved line about items it does not list.

Stored once, as a property of its source with its quote, never as a rule
on a material (D31); only an anchored line approved in its batch is one
(D34).
"""

import uuid
from dataclasses import dataclass

from src.domain.knowledge_base.source import SourceId


@dataclass(frozen=True, slots=True)
class CatchAllLine:
    # The catch-all proposal approval wrote this line from.
    id: uuid.UUID
    source_document_id: SourceId
    quote: str
    # The batch the line was approved in.
    batch_id: uuid.UUID

    def __post_init__(self) -> None:
        if not self.quote.strip():
            raise ValueError("a catch-all line quotes its source")
