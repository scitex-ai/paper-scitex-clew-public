"""Incident 7: the vendored writer engine drifts from the pinned scitex-writer.

The compile runs the engine vendored under ``.scitex/writer`` (its version is
recorded in ``00_shared/.scitex-writer-vendored-version`` and
``00_shared/scitex_writer_version.tex``), while Python code (``render_claims``,
``scripts/register_claims.py``) imports the INSTALLED scitex-writer. Both must
be the same release, pinned in requirements-dev.in and resolved in the lock.
"""

from __future__ import annotations

import re

from ._common import REPO, Finding, read_source

RULE = "engine_drift"
SHARED = REPO / ".scitex" / "writer" / "00_shared"
SOURCES = {
    "vendored marker": (SHARED / ".scitex-writer-vendored-version", re.compile(r"^\s*(\S+)\s*$", re.MULTILINE)),
    "engine version tex": (SHARED / "scitex_writer_version.tex", re.compile(r"\\def\\ScitexWriterVersion\{([^}]+)\}")),
    "requirements-dev.in pin": (REPO / "requirements-dev.in", re.compile(r"^scitex-writer==(\S+)", re.MULTILINE)),
    "requirements-dev.lock": (REPO / "requirements-dev.lock", re.compile(r"^scitex-writer==(\S+)", re.MULTILINE)),
}  # fmt: skip


def versions() -> dict[str, str | None]:
    out = {}
    for name, (path, pat) in SOURCES.items():
        found = pat.search(read_source(path)) if path.is_file() else None
        out[name] = found.group(1) if found else None
    return out


def check() -> list[Finding]:
    found = versions()
    findings = []
    for name, version in found.items():
        if version is None:
            path = SOURCES[name][0].relative_to(REPO)
            findings.append(
                Finding(RULE, str(path), 0, f"no scitex-writer version in {name}")
            )
    distinct = {v for v in found.values() if v}
    if len(distinct) > 1:
        detail = ", ".join(f"{k}={v}" for k, v in found.items())
        findings.append(
            Finding(
                RULE,
                "requirements-dev.in",
                0,
                f"scitex-writer versions disagree: {detail}",
            )
        )
    return findings
