"""CSV rendering with spreadsheet-formula neutralisation.

An export is the one place where data the system only *stored* becomes a file a
human opens in Excel or LibreOffice. A cell that begins with ``=``, ``+``, ``-``
or ``@`` is evaluated as a formula there, so a value that was merely recorded
can turn into an exfiltration attempt or a corrupted workbook.

Quoting does not help: a CSV reader removes the quotes before the spreadsheet
parses the formula. The only reliable mitigation is to change the cell so it no
longer starts with a formula leader — this module prefixes such cells with a
single apostrophe, which spreadsheets treat as "literal text" and do not display.

The check has to survive leading whitespace and control characters. ``" =1+1"``
and ``"\\t=1+1"`` are both formulas after a spreadsheet trims them, so the scan
skips that prefix before deciding.

The B1 order export keeps its own, narrower helper; this module is deliberately
separate so tightening the rule here cannot change an accepted response.
"""

from __future__ import annotations

import csv
import io
import unicodedata
from typing import Any, Final

#: Characters that make a spreadsheet treat the cell as a formula.
FORMULA_LEADERS: Final[frozenset[str]] = frozenset({"=", "+", "-", "@"})

#: The character that turns a formula into literal text.
NEUTRALISER: Final[str] = "'"

#: UTF-8 byte-order mark. Excel needs it to detect UTF-8, otherwise non-ASCII
#: text is decoded with the local ANSI code page.
UTF8_BOM: Final[bytes] = b"\xef\xbb\xbf"

#: Line terminator. CRLF is what RFC 4180 specifies and what Excel expects.
LINE_TERMINATOR: Final[str] = "\r\n"

#: Unicode general categories a spreadsheet may strip before parsing. ``Cc`` is
#: the control block (TAB, CR, LF, NUL); ``Cf`` is formatting (zero-width space,
#: BOM). ``str.isspace`` covers the rest: NBSP, the EN QUAD family, the line and
#: paragraph separators, the ideographic space.
_IGNORABLE_CATEGORIES: Final[frozenset[str]] = frozenset({"Cc", "Cf"})


def _is_ignorable(ch: str) -> bool:
    """True for a character a spreadsheet may skip before the formula leader.

    Only characters that carry no visible width qualify. A leading ``-`` is not
    ignorable, it *is* a leader, so a negative number is still neutralised.
    """
    if ch.isspace():
        return True
    return unicodedata.category(ch) in _IGNORABLE_CATEGORIES


def _first_meaningful(text: str) -> str:
    """The first character a spreadsheet would see, or ``""`` if none."""
    for ch in text:
        if not _is_ignorable(ch):
            return ch
    return ""


def sanitize_cell(value: Any) -> str:
    """Render one cell so a spreadsheet cannot execute it.

    ``None`` becomes an empty cell; everything else is stringified. A cell is
    prefixed with an apostrophe when its first *visible* character is a formula
    leader — which is what makes ``" =1+1"``, ``"\\t=1+1"`` and ``"\\u00a0=1+1"``
    as dangerous as a bare ``"=1+1"``.

    Padding that leads to ordinary text is left alone: ``"\\thello"`` is not a
    formula, and prefixing it would corrupt a legitimate value.

    Only the exported representation changes. The database value is never
    rewritten, so an operator can still see the original text once the cell is
    edited.
    """
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    if _first_meaningful(text) in FORMULA_LEADERS:
        return NEUTRALISER + text
    return text


def render_csv(header: tuple[str, ...], rows: list[tuple[Any, ...]]) -> bytes:
    """Render a complete CSV document, BOM included.

    Used for the header-only case and for small payloads; the endpoint streams
    larger results in chunks through :func:`write_row` instead.
    """
    buffer = io.StringIO()
    write_row(buffer, header)
    for row in rows:
        write_row(buffer, row)
    return UTF8_BOM + buffer.getvalue().encode("utf-8")


def write_row(buffer: io.StringIO, cells: tuple[Any, ...] | list[Any]) -> None:
    """Append one sanitised row.

    ``csv.writer`` handles commas, quotes and embedded newlines; sanitisation is
    applied first because quoting cannot stop a formula.
    """
    writer = csv.writer(
        buffer,
        lineterminator=LINE_TERMINATOR,
        quoting=csv.QUOTE_MINIMAL,
    )
    writer.writerow([sanitize_cell(cell) for cell in cells])


def drain(buffer: io.StringIO) -> bytes:
    """Take everything written so far and reset the buffer."""
    payload = buffer.getvalue()
    buffer.seek(0)
    buffer.truncate(0)
    return payload.encode("utf-8")
