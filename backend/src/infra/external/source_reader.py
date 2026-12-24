"""Source readers: fetched HTML or PDF read into text, a line each.

HTML uses the standard library's html.parser. Each block element starts
a new line, so a passage found later follows the page's own lines;
inline markup (em, a, span) stays inside its line. Script, style and
template content is dropped, and the <title> is kept apart as the page's
title.

A PDF is read by pdf_text in a child process capped in memory and time.
"""

import json
import logging
import math
import re
import signal
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Final, cast, override

from src.domain.ingestion.registered_source import page_numbers
from src.domain.ingestion.source_fetcher import (
    SourceFetchResult,
    SourceReading,
    UnreadableSourceError,
)
from src.infra.external.pdf_text import (
    EXIT_PAGES_BEYOND,
    EXIT_TOO_LARGE,
    IN_COLUMNS,
)

logger = logging.getLogger(__name__)

_BLOCK_TAGS: Final = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "body",
        "br",
        "caption",
        "dd",
        "details",
        "dialog",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "summary",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
)
_DROPPED_TAGS: Final = frozenset(
    {"head", "noscript", "script", "style", "svg", "template"}
)
_SPACE: Final = re.compile(r"\s+")


class _TextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.title_parts: list[str] = []
        self._line: list[str] = []
        self._dropped_depth: int = 0
        self._in_title: bool = False

    def _end_line(self) -> None:
        line = _SPACE.sub(" ", "".join(self._line)).strip()
        if line:
            self.lines.append(line)
        self._line = []

    @override
    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag == "title":
            self._in_title = True
        elif tag in _DROPPED_TAGS:
            self._dropped_depth += 1
        elif tag in _BLOCK_TAGS:
            self._end_line()

    @override
    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag in _BLOCK_TAGS:
            self._end_line()

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag in _DROPPED_TAGS:
            self._dropped_depth = max(0, self._dropped_depth - 1)
        elif tag in _BLOCK_TAGS:
            self._end_line()

    @override
    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        elif self._dropped_depth == 0:
            self._line.append(data)

    @override
    def close(self) -> None:
        super().close()
        self._end_line()


def _charset(content_type: str) -> str:
    match = re.search(r"charset=([\w-]+)", content_type, re.IGNORECASE)
    return match.group(1) if match else "utf-8"


class HtmlSourceReader:
    def read(
        self,
        fetched: SourceFetchResult,
        pages: str | None = None,
        *,
        in_columns: bool = False,
    ) -> SourceReading:
        _ = pages, in_columns
        if "html" not in fetched.content_type.lower():
            raise UnreadableSourceError(
                f"cannot read {fetched.url!r}: content type"
                + f" {fetched.content_type!r} is not HTML"
            )
        try:
            markup = fetched.body.decode(_charset(fetched.content_type))
        except LookupError, UnicodeDecodeError:
            markup = fetched.body.decode("utf-8", errors="replace")
        collector = _TextCollector()
        collector.feed(markup)
        collector.close()
        title = _SPACE.sub(" ", "".join(collector.title_parts)).strip()
        return SourceReading(
            title=title or None, text="\n".join(collector.lines)
        )


# Ample for a long plan: reading the state plan's five pages takes about
# 60 MB and a second.
PDF_MEMORY_CAP_BYTES: Final = 2**30
PDF_TIME_LIMIT_S: Final = 60.0
_BACKEND: Final = Path(__file__).resolve().parents[3]


class PdfSourceReader:
    """Reads a PDF in a child process (pdf_text), so a PDF whose streams
    unpack past the memory cap, or that reads past the time limit, is
    refused rather than taking the run down with it."""

    _memory_cap_bytes: int
    _time_limit_s: float

    def __init__(
        self,
        memory_cap_bytes: int = PDF_MEMORY_CAP_BYTES,
        time_limit_s: float = PDF_TIME_LIMIT_S,
    ) -> None:
        self._memory_cap_bytes = memory_cap_bytes
        self._time_limit_s = time_limit_s

    def read(
        self,
        fetched: SourceFetchResult,
        pages: str | None = None,
        *,
        in_columns: bool = False,
    ) -> SourceReading:
        wanted = page_numbers(pages) if pages else None
        command = [
            sys.executable,
            "-m",
            "src.infra.external.pdf_text",
            "" if wanted is None else str(wanted.start),
            "" if wanted is None else str(wanted.stop - 1),
            str(self._memory_cap_bytes),
            str(math.ceil(self._time_limit_s)),
            IN_COLUMNS if in_columns else "",
        ]
        too_slow = (
            f"cannot read {fetched.url!r}: it took longer than"
            + f" {self._time_limit_s:g}s to read"
        )
        try:
            done = subprocess.run(
                command,
                input=fetched.body,
                capture_output=True,
                timeout=self._time_limit_s,
                cwd=_BACKEND,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise UnreadableSourceError(too_slow) from exc
        code = done.returncode
        detail = done.stderr.decode(errors="replace").strip()
        if code == 0:
            found = cast(dict[str, object], json.loads(done.stdout))
            return self._reading(fetched.url, found)
        if code == EXIT_PAGES_BEYOND:
            raise UnreadableSourceError(
                f"cannot read pages {pages} of {fetched.url!r}: it has"
                + f" {detail} pages"
            )
        if code == -signal.SIGXCPU:
            raise UnreadableSourceError(too_slow)
        if code in (EXIT_TOO_LARGE, -signal.SIGKILL, -signal.SIGSEGV):
            raise UnreadableSourceError(
                f"cannot read {fetched.url!r}: it is too large to read"
                + f" within {self._memory_cap_bytes // 2**20} MB"
            )
        last_line = detail.splitlines()[-1] if detail else f"exit {code}"
        raise UnreadableSourceError(
            f"cannot read {fetched.url!r} as a PDF: {last_line}"
        )

    @staticmethod
    def _reading(url: str, found: dict[str, object]) -> SourceReading:
        missing = cast(dict[str, list[str]], found["missing"])
        for page, words in missing.items():
            logger.warning(
                "pdf %s page %s: %d words not read: %s",
                url,
                page,
                len(words),
                " ".join(words)[:300],
            )
        title = found["title"]
        return SourceReading(
            title=title if isinstance(title, str) else None,
            text="\n".join(cast(list[str], found["lines"])),
        )


class SourceFormatReader:
    """Reads a fetched body as a PDF or as HTML, by its content type."""

    _html: HtmlSourceReader
    _pdf: PdfSourceReader

    def __init__(self) -> None:
        self._html = HtmlSourceReader()
        self._pdf = PdfSourceReader()

    def read(
        self,
        fetched: SourceFetchResult,
        pages: str | None = None,
        *,
        in_columns: bool = False,
    ) -> SourceReading:
        if "pdf" in fetched.content_type.lower():
            return self._pdf.read(fetched, pages, in_columns=in_columns)
        return self._html.read(fetched, pages)
