"""Incident 13: paper Python ran on an interpreter with a stale scitex-writer.

The Makefile's paper targets (compile, register-claims, paper-evidence, ...)
run on ``PAPER_PYTHON`` (default: the pinned test venv). The vendored engine
calls back into the INSTALLED scitex-writer (``SCITEX_WRITER_PYTHON``), so a
host ``python3`` with an older writer silently produced different compile
outputs (absolute figure paths, 2026-11-29). This check runs BY the
interpreter a target is about to use and fails unless its scitex-writer is
the release pinned in requirements-dev.in: older is below the floor, newer
disagrees with the vendored engine (see ``_drift``).
"""

from __future__ import annotations

import sys
from importlib import metadata

from ._common import Finding, read_source
from ._drift import SOURCES

RULE = "paper_python"
PIN_SOURCE = "requirements-dev.in pin"


def _release(version: str) -> tuple[int, ...]:
    """``"2.47.1"`` -> ``(2, 47, 1)``; non-numeric suffixes are dropped."""
    parts = []
    for piece in version.split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def pinned_writer() -> str | None:
    path, pattern = SOURCES[PIN_SOURCE]
    found = pattern.search(read_source(path)) if path.is_file() else None
    return found.group(1) if found else None


def check(installed: str | None = None, pinned: str | None = None) -> list[Finding]:
    """Findings for this interpreter's scitex-writer against the pin."""
    pinned = pinned if pinned is not None else pinned_writer()
    if pinned is None:
        return [Finding(RULE, "requirements-dev.in", 0, "no scitex-writer== pin")]
    if installed is None:
        try:
            installed = metadata.version("scitex-writer")
        except metadata.PackageNotFoundError:
            installed = None
    where = sys.executable
    if installed is None:
        return [
            Finding(RULE, where, 0, f"scitex-writer is not installed (pin {pinned})")
        ]
    if _release(installed) < _release(pinned):
        return [
            Finding(
                RULE,
                where,
                0,
                f"scitex-writer {installed} is OLDER than the pin {pinned}: "
                "run `make test-env` or set PAPER_PYTHON to the pinned venv",
            )
        ]
    if _release(installed) != _release(pinned):
        return [
            Finding(
                RULE,
                where,
                0,
                f"scitex-writer {installed} != pin {pinned} (the vendored engine "
                "is the pinned release)",
            )
        ]
    print(f"[paper-python] {where}: scitex-writer {installed} (pin {pinned})")
    return []
