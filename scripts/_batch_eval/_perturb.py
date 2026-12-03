"""The hash-different PLACEHOLDER of an ablated input (E2 minimality).

Imported by the host (``scripts._batch_eval._perturb``) and inside the image
(``/evbin/_perturb.py`` by bare name), so it uses the standard library only.

The placeholder keeps a text file's SYNTAX and changes every value in it:
ASCII letters are rotated by 13 (ROT13) and decimal digits by 1, while
punctuation, whitespace and line structure stay. A CSV, TSV, JSON or YAML
file therefore still parses, but every name and number in it differs, so a
claim that depends on the content changes or fails, and a claim that does
not depend on it (a file read and then unused) still reproduces. A file that
is not UTF-8 text is replaced by its bitwise complement; it is then expected
to fail to parse, which biases a binary input towards "necessary" (a
conservative bias against finding unnecessary nodes).

A second, STRUCTURAL placeholder (``how="truncate"``) keeps the first half
of the lines (of the bytes for a single-line or binary file): a claim that
depends on the file's size or row count, which the rotation preserves,
breaks under it. A placeholder is never equal to the input: one with
nothing to change gets one byte appended.
"""

from __future__ import annotations

from pathlib import Path

_LOW = "abcdefghijklmnopqrstuvwxyz"
_DIG = "0123456789"
_TABLE = str.maketrans(
    _LOW + _LOW.upper() + _DIG,
    _LOW[13:] + _LOW[:13] + (_LOW[13:] + _LOW[:13]).upper() + _DIG[1:] + _DIG[:1],
)


def _truncate(data: bytes) -> bytes:
    lines = data.splitlines(keepends=True)
    if len(lines) > 1:
        return b"".join(lines[: (len(lines) + 1) // 2])
    return data[: len(data) // 2]


def perturb_bytes(data: bytes, how: str = "rotate") -> tuple[bytes, str]:
    """``(placeholder, kind)`` for ``data``; kind is ``text`` or ``binary``.

    ``how``: ``rotate`` (values changed, syntax kept) or ``truncate`` (first
    half kept).
    """
    if how not in ("rotate", "truncate"):
        raise ValueError(f"unknown placeholder {how!r}")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        kind = "binary"
        out = _truncate(data) if how == "truncate" else bytes(b ^ 0xFF for b in data)
    else:
        kind = "text"
        out = _truncate(data) if how == "truncate" else text.translate(_TABLE).encode("utf-8")
    if out == data:  # nothing to rotate (e.g. empty or punctuation only)
        out += b"\n"
    return out, kind


def perturb_file(path: Path, how: str = "rotate") -> str:
    """Replace ``path``'s bytes by its placeholder in place; return the kind."""
    out, kind = perturb_bytes(path.read_bytes(), how)
    path.write_bytes(out)
    return kind
