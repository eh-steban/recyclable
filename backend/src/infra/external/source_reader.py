"""Source readers: fetched HTML or PDF read into text, a line each.

HTML uses the standard library's html.parser. Each block element starts
a new line, so a passage found later follows the page's own lines;
inline markup (em, a, span) stays inside its line. Script, style,
template and hidden content is dropped, and the <title> is kept apart as
the page's title.

A PDF is read by pdf_text in a child process capped in memory and time.
"""

import json
import logging
import math
import re
import signal
import subprocess
import sys
from collections.abc import Set
from html.parser import HTMLParser
from pathlib import Path
from typing import Final, cast, override

from opentelemetry import trace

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
tracer = trace.get_tracer(__name__)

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
_VOID_TAGS: Final = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link"}
    | {"meta", "source", "track", "wbr"}
)
# An open tag of the first kind ends at one of the second, unless one of the
# third stands between: HTML lets these go unclosed.
_ENDED_BY: Final = (
    ({"li"}, {"li"}, {"ul", "ol", "menu"}),
    ({"dt", "dd"}, {"dt", "dd"}, {"dl"}),
    ({"td", "th"}, {"td", "th", "tr", "tbody", "tfoot"}, {"table"}),
    ({"tr"}, {"tr", "tbody", "tfoot"}, {"table"}),
    ({"option"}, {"option", "optgroup"}, {"select"}),
    ({"thead", "tbody", "tfoot"}, {"tbody", "tfoot"}, {"table"}),
    ({"p"}, _BLOCK_TAGS - {"br"}, {"button", "td", "th"}),
)
# Bounds the time a page of nested tags takes; a real one nests under 100.
_MOST_OPEN: Final = 500
_COMMENT: Final = re.compile(r"/\*.*?\*/", re.DOTALL)
_SPACE: Final = re.compile(r"\s+")
# Zero-width and direction marks, which would show the owner other text than
# the quote holds.
_UNSEEN: Final = re.compile(
    "[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]"
)


class _TextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.title_parts: list[str] = []
        self._line: list[str] = []
        self._dropped_depth: int = 0
        self._in_title: bool = False
        self.hidden_parts: list[str] = []
        # Each open element, and whether it hides what it holds.
        self._open: list[tuple[str, bool]] = []

    def _end_line(self) -> None:
        line = _SPACE.sub(" ", _UNSEEN.sub("", "".join(self._line))).strip()
        if line:
            self.lines.append(line)
        self._line = []

    @override
    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        self._opened(tag, attrs)
        if tag == "title":
            self._in_title = True
        elif tag in _DROPPED_TAGS:
            self._dropped_depth += 1
        elif tag in _BLOCK_TAGS:
            self._end_line()

    def _opened(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._dropped_depth > 0:
            return
        for tags, enders, within in _ENDED_BY:
            if tag in enders:
                self._close(tags, within)
        if tag not in _VOID_TAGS:
            if len(self._open) >= _MOST_OPEN:
                raise UnreadableSourceError(
                    f"HTML nested more than {_MOST_OPEN} elements deep"
                )
            self._open.append((tag, _is_hidden(tag, dict(attrs))))

    def _close(self, tags: Set[str], within: Set[str] = frozenset()) -> None:
        """Close the innermost open element of `tags`, and all inside it."""
        for at in range(len(self._open) - 1, -1, -1):
            if self._open[at][0] in tags:
                del self._open[at:]
                return
            if self._open[at][0] in within:
                return

    @override
    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        # A browser takes "<div/>" for an opening tag.
        if tag != "title" and tag not in _DROPPED_TAGS:
            self.handle_starttag(tag, attrs)

    @override
    def handle_endtag(self, tag: str) -> None:
        if self._dropped_depth == 0 or tag in _DROPPED_TAGS:
            # An inline tag never closes the block it stands in.
            self._close({tag}, set() if tag in _BLOCK_TAGS else _BLOCK_TAGS)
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
        elif self._dropped_depth > 0:
            return
        elif any(hides for _, hides in self._open):
            self.hidden_parts.append(data)
        else:
            self._line.append(data)

    @override
    def close(self) -> None:
        super().close()
        self._end_line()


def _is_hidden(tag: str, attrs: dict[str, str | None]) -> bool:
    """Whether a visitor never sees the element, so no rule may quote it.
    One hidden by a stylesheet, or placed off the screen, still reads."""
    if "hidden" in attrs and (attrs["hidden"] or "").lower() != "until-found":
        return True
    if tag == "dialog" and "open" not in attrs:
        return True
    style: dict[str, str] = {}
    for part in _COMMENT.sub("", attrs.get("style") or "").split(";"):
        name, _, value = part.partition(":")
        style[name.strip().lower()] = value.split("!")[0].strip().lower()
    return (
        style.get("display") == "none"
        or style.get("visibility") in ("hidden", "collapse")
        or style.get("opacity") in ("0", "0%", "0.0")
    )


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
        except LookupError, UnicodeError:
            markup = fetched.body.decode("utf-8", errors="replace")
        collector = _TextCollector()
        collector.feed(markup)
        collector.close()
        hidden = _SPACE.sub(" ", " ".join(collector.hidden_parts)).strip()
        if hidden:
            logger.warning(
                "html %s: hidden text not read: %s", fetched.url, hidden[:300]
            )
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

    @tracer.start_as_current_span("read_source")
    def read(
        self,
        fetched: SourceFetchResult,
        pages: str | None = None,
        *,
        in_columns: bool = False,
    ) -> SourceReading:
        if "pdf" in fetched.content_type.lower():
            reading = self._pdf.read(fetched, pages, in_columns=in_columns)
        else:
            reading = self._html.read(fetched, pages)
        trace.get_current_span().set_attribute(
            "source.text_chars", len(reading.text)
        )
        return reading
