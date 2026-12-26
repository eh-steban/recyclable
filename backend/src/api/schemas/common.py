"""Wire models shared by the page routes and the lookup route."""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict


class ErrorEnvelope(BaseModel):
    """The body of every application error: `{ "error": "<code>" }`."""

    error: str


class CitationWire(BaseModel):
    """A source citation; `quote` is omitted when no quote is held."""

    title: str
    url: str
    quote: str | None = None

    model_config: ClassVar[ConfigDict] = ConfigDict(populate_by_name=True)
