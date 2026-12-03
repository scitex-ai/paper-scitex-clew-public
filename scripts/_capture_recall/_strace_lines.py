"""Low-level strace line parsing: C-escapes, call splitting, ``-y`` annotations.

Pure text handling, no filesystem access; :mod:`._strace` builds events on it.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable

_ESC = {"n": b"\n", "t": b"\t", "r": b"\r", "v": b"\v", "f": b"\f", "\\": b"\\"}


def _cunescape(s: str) -> str:
    """Decode strace's C-style escapes (octal, hex, \\\", \\n ...) to a path."""
    out = bytearray()
    i = 0
    while i < len(s):
        c = s[i]
        if c != "\\" or i + 1 == len(s):
            out += c.encode("utf-8", "surrogateescape")
            i += 1
            continue
        n = s[i + 1]
        if n in "01234567":
            j = i + 1
            while j < len(s) and j < i + 4 and s[j] in "01234567":
                j += 1
            out.append(int(s[i + 1 : j], 8) & 0xFF)
            i = j
        elif n == "x":
            out.append(int(s[i + 2 : i + 4], 16))
            i += 4
        else:
            out += _ESC.get(n, n.encode("utf-8", "surrogateescape"))
            i += 2
    return os.fsdecode(bytes(out))


def _skip_quoted(text: str, i: int) -> int:
    """Index just past the closing quote of the string starting at ``i``."""
    i += 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == '"':
            return i + 1
        i += 1
    return i


def _split_call(text: str) -> tuple[str, list[str], str] | None:
    """``name(a, b, ...) = ret`` -> (name, [args], ret); None if not a call."""
    m = re.match(r"(\w+)\(", text)
    if not m:
        return None
    args: list[str] = []
    cur: list[str] = []
    depth = 0
    i = m.end()
    while i < len(text):
        c = text[i]
        if c == '"':
            j = _skip_quoted(text, i)
            cur.append(text[i:j])
            i = j
            continue
        if c == "<":  # -y annotation; '>' inside is escaped as \76
            j = text.find(">", i)
            j = len(text) if j < 0 else j + 1
            cur.append(text[i:j])
            i = j
            continue
        if c in "[{(":
            depth += 1
        elif c in "]}":
            depth -= 1
        elif c == ")":
            if depth == 0:
                args.append("".join(cur).strip())
                break
            depth -= 1
        elif c == "," and depth == 0:
            args.append("".join(cur).strip())
            cur = []
            i += 1
            continue
        cur.append(c)
        i += 1
    else:
        return None
    rest = re.match(r"\s*=\s*(.*)$", text[i + 1 :])
    if not rest:
        return None
    return m.group(1), [a for a in args if a != ""], rest.group(1).strip()


def _qstr(tok: str) -> str | None:
    m = re.match(r'"((?:[^"\\]|\\.)*)"', tok)
    return _cunescape(m.group(1)) if m else None


def _annot(tok: str) -> str | None:
    m = re.search(r"<((?:[^>\\]|\\.)*)>", tok)
    if not m:
        return None
    p = _cunescape(m.group(1))
    return p.removesuffix(" (deleted)")


def _ok(ret: str) -> bool:
    return bool(ret) and not ret.startswith("-1") and not ret.startswith("?")


def _merged_lines(lines: Iterable[str]) -> Iterable[tuple[int, str]]:
    """Yield (pid, call-text) with ``<unfinished ...>``/``resumed`` joined."""
    pending: dict[int, str] = {}
    for raw in lines:
        line = raw.rstrip("\n")
        m = re.match(r"^(\d+)\s+(.*)$", line)
        pid, body = (int(m.group(1)), m.group(2)) if m else (0, line)
        if body.startswith(("---", "+++")):
            continue
        if body.endswith("<unfinished ...>"):
            pending[pid] = body[: -len("<unfinished ...>")].rstrip()
            continue
        r = re.match(r"^<\.\.\. \w+ resumed>\s?(.*)$", body)
        if r:
            head = pending.pop(pid, None)
            if head is None:
                continue
            tail = r.group(1)
            sep = "" if head.endswith("(") or tail.startswith(")") else ", "
            body = head + sep + tail
        yield pid, body
