"""Minimal PDFs, built in memory, for reading PDFs offline."""

from collections.abc import Sequence
from dataclasses import dataclass


def _escape(line: str) -> str:
    return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _page_stream(lines: Sequence[str]) -> bytes:
    shown = "".join(f"({_escape(line)}) Tj 0 -14 Td " for line in lines)
    return f"BT /F1 10 Tf 40 760 Td {shown}ET".encode("latin-1")


@dataclass(frozen=True)
class Joined:
    """A cell drawn with no border above it, joined to the cell above."""

    text: str = ""


@dataclass(frozen=True)
class Open:
    """A cell drawn with no border on its left, so it closes no box."""

    text: str


@dataclass(frozen=True)
class Wide:
    """A row of one cell across every column, as a section heading."""

    text: str


Cell = str | Joined | Open
Row = Sequence[Cell] | Wide

COLUMN_X: tuple[float, ...] = (40, 140, 400, 560)
_LINE_HEIGHT = 12


def _text_at(x: float, y: float, text: str, size: int = 9) -> str:
    return f"BT /F1 {size} Tf 1 0 0 1 {x} {y} Tm ({_escape(text)}) Tj ET "


def placed_page(
    texts: Sequence[tuple[float, float, str]],
    large: Sequence[tuple[float, float, str]] = (),
) -> bytes:
    """A page stream showing each text at its (x, y), some of it large."""
    shown = [_text_at(x, y, text) for x, y, text in texts]
    shown += [_text_at(x, y, text, size=30) for x, y, text in large]
    return "".join(shown).encode("latin-1")


def table_page(
    above: Sequence[str],
    rows: Sequence[Row],
    below: Sequence[str] = (),
    *,
    column_x: Sequence[float] = COLUMN_X,
    loose: Sequence[tuple[float, float, str]] = (),
) -> bytes:
    """A page stream: lines of text, a ruled table, more text.

    The table's first row's top is at y = 750 less 14 per line above it,
    and a row of one line is 20 high. A cell's text wraps at each "\n". A
    Joined cell has no border above it, as a merged cell, and shows its own
    text, if any, in its row. `loose` text is shown at (x, y) as given.
    """
    out = [_text_at(40, 760 - 14 * i, line) for i, line in enumerate(above)]
    top = 760 - 14 * len(above) - 10
    y = top
    left, right = column_x[0], column_x[-1]
    for row in rows:
        if isinstance(row, Wide):
            out.append(f"{left} {y} m {right} {y} l S ")
            out.append(f"{left} {y} m {left} {y - 20} l S ")
            out.append(f"{right} {y} m {right} {y - 20} l S ")
            out.append(_text_at(left + 4, y - 12, row.text))
            y -= 20
            continue
        texts = [c if isinstance(c, str) else c.text for c in row]
        height = _LINE_HEIGHT * max(t.count("\n") + 1 for t in texts) + 8
        for column, (cell, text) in enumerate(zip(row, texts, strict=True)):
            x0, x1 = column_x[column], column_x[column + 1]
            if not isinstance(cell, Joined):
                out.append(f"{x0} {y} m {x1} {y} l S ")
            if not isinstance(cell, Open):
                out.append(f"{x0} {y} m {x0} {y - height} l S ")
            for n, part in enumerate(text.split("\n")):
                out.append(_text_at(x0 + 4, y - 12 - _LINE_HEIGHT * n, part))
        out.append(f"{right} {y} m {right} {y - height} l S ")
        y -= height
    out.append(f"{left} {y} m {right} {y} l S ")
    out.extend(
        _text_at(40, y - 20 - 14 * i, line) for i, line in enumerate(below)
    )
    out.extend(_text_at(x, ty, text) for x, ty, text in loose)
    return "".join(out).encode("latin-1")


@dataclass(frozen=True)
class Compressed:
    """A page stream stored deflated, as most PDFs store theirs."""

    deflated: bytes


def grid_page(size: int) -> bytes:
    """A page stream ruled into a size-by-size grid, with fine print over
    it: slow to read as tables."""
    lines: list[str] = []
    for i in range(size + 1):
        x = 20 + 570 * i / size
        y = 20 + 750 * i / size
        lines.append(
            f"{x:.2f} 20 m {x:.2f} 770 l S 20 {y:.2f} m 590 {y:.2f} l S "
        )
    shown = "(xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx) Tj 0 4 Td " * 150
    return ("".join(lines) + f"BT /F1 2 Tf 1 0 0 1 22 22 Tm {shown}ET").encode()


def text_pdf(
    pages: Sequence[Sequence[str] | bytes | Compressed],
    title: str | None = None,
) -> bytes:
    """A PDF whose page n (1-based) shows `pages[n - 1]`: a line each, or a
    page stream such as `table_page` builds; titled in its metadata if
    given."""
    count = len(pages)
    font = 3
    first_page = 4
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        (
            "<< /Type /Pages /Count "
            + str(count)
            + " /Kids ["
            + " ".join(f"{first_page + 2 * i} 0 R" for i in range(count))
            + "] >>"
        ).encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, page in enumerate(pages):
        flate = " /Filter /FlateDecode" if isinstance(page, Compressed) else ""
        if isinstance(page, Compressed):
            stream = page.deflated
        elif isinstance(page, bytes):
            stream = page
        else:
            stream = _page_stream(page)
        objects.append(
            (
                "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792]"
                + f" /Resources << /Font << /F1 {font} 0 R >> >>"
                + f" /Contents {first_page + 2 * i + 1} 0 R >>"
            ).encode()
        )
        objects.append(
            f"<< /Length {len(stream)}{flate} >>\nstream\n".encode()
            + stream
            + b"\nendstream"
        )
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    info = ""
    if title is not None:
        offsets.append(len(out))
        info = f" /Info {len(objects) + 1} 0 R"
        out += (
            f"{len(objects) + 1} 0 obj\n<< /Title ({_escape(title)}) >>"
            + "\nendobj\n"
        ).encode("latin-1")
    xref = len(out)
    count_objects = len(offsets) + 1
    out += f"xref\n0 {count_objects}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += (
        f"trailer\n<< /Size {count_objects} /Root 1 0 R{info} >>\n"
        + f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)
