"""Incident 5: held-out cohort material (config/heldout_paths.txt).

``is_heldout`` is the single matcher used by the Claude PreToolUse hook, the
evidence report and the reference report below.

The reference report lists every DEVELOPMENT file (Makefile, scripts/,
tests/) whose text names held-out material. Lines carrying
``heldout-ok: <reason>`` are accepted (the held-out pipeline itself, e.g. the
out-of-band verifier, which must name the cohorts it scores).
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from ._common import REPO, Finding, read_source

RULE = "heldout_references"
PATTERNS_FILE = REPO / "config" / "heldout_paths.txt"
ACK = "heldout-ok:"
SCANNED = ("Makefile", "scripts", "tests")
#: The guard's own sources must name what they guard.
SELF = {
    "config/heldout_paths.txt",
    "scripts/_enforce/_heldout.py",
    "tests/scripts/test_enforcement.py",
}
TEXT_SUFFIXES = {
    ".py",
    ".sh",
    ".mk",
    ".yaml",
    ".yml",
    ".txt",
    ".json",
    ".toml",
    ".cfg",
    "",
}


@cache
def patterns(path: Path = PATTERNS_FILE) -> tuple[re.Pattern, ...]:
    out = []
    for raw in read_source(path).splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            out.append(re.compile(line))
    return tuple(out)


def match(text: str) -> str | None:
    """The first held-out pattern found in ``text`` (or None)."""
    for pat in patterns():
        if pat.search(text):
            return pat.pattern
    return None


def is_heldout(path_or_text: str) -> bool:
    return match(path_or_text) is not None


def _files() -> list[Path]:
    out = []
    for name in SCANNED:
        root = REPO / name
        if root.is_file():
            out.append(root)
            continue
        for path in root.rglob("*"):
            if "__pycache__" in path.parts or "_out" in path.name:
                continue
            if (
                path.is_file()
                and not path.is_symlink()
                and path.suffix in TEXT_SUFFIXES
            ):
                out.append(path)
    return sorted(out)


def check() -> list[Finding]:
    findings = []
    for path in _files():
        rel = str(path.relative_to(REPO))
        if rel in SELF or is_heldout(rel):
            continue
        try:
            text = read_source(path)
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            hit = match(line)
            if hit and ACK not in line:
                findings.append(
                    Finding(RULE, rel, lineno, f"names held-out material (/{hit}/)")
                )
    return findings
