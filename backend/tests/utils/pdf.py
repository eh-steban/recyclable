"""A minimal text PDF, built in memory, for reading PDFs offline."""

from collections.abc import Sequence


def _escape(line: str) -> str:
    return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _page_stream(lines: Sequence[str]) -> bytes:
    shown = "".join(f"({_escape(line)}) Tj 0 -14 Td " for line in lines)
    return f"BT /F1 10 Tf 40 760 Td {shown}ET".encode("latin-1")


def text_pdf(pages: Sequence[Sequence[str]]) -> bytes:
    """A PDF whose page n (1-based) shows `pages[n - 1]`, a line each."""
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
    for i, lines in enumerate(pages):
        stream = _page_stream(lines)
        objects.append(
            (
                "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792]"
                + f" /Resources << /Font << /F1 {font} 0 R >> >>"
                + f" /Contents {first_page + 2 * i + 1} 0 R >>"
            ).encode()
        )
        objects.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode()
            + stream
            + b"\nendstream"
        )
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        + f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)
