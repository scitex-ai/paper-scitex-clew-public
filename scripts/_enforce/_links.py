"""Incident 9: broken relative links in tracked Markdown (no network).

Every ``[text](target)`` in a tracked ``*.md`` whose target is a relative
path (not ``http(s)://``, ``mailto:``, or a pure ``#anchor``) must resolve to
an existing file or directory. Links into held-out material are not followed
and not reported. Runs in CI on every PR, docs-only ones included.
"""

from __future__ import annotations

import re
import subprocess
from urllib.parse import unquote

from ._common import REPO, Finding, read_source
from ._heldout import is_heldout

RULE = "docs_links"
_LINK = re.compile(r"(?<!!)\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_FENCE = re.compile(r"^\s*(```|~~~)")
_EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|#|//)", re.IGNORECASE)
#: Trees that are historical or vendored and not maintained as docs.
SKIP_PREFIXES = (
    ".scitex/writer/", "externals/", "docs/old/", "docs/to_claude/", ".claude/", "_skills/",
)  # fmt: skip
#: Per-machine local notes are never in a checkout CI sees, so not checkable.
LOCAL_ONLY = re.compile(r"(^|/)GITIGNORED/")


def tracked_markdown() -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "*.md"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [p for p in out.splitlines() if not p.startswith(SKIP_PREFIXES)]


def check() -> list[Finding]:
    findings = []
    for rel in tracked_markdown():
        path = REPO / rel
        if not path.is_file():
            continue
        fenced = False
        for lineno, line in enumerate(
            read_source(path, errors="replace").splitlines(), 1
        ):
            if _FENCE.match(line):
                fenced = not fenced
            if fenced:
                continue
            for target in _LINK.findall(re.sub(r"`[^`]*`", "", line)):
                if _EXTERNAL.match(target):
                    continue
                file_part = unquote(target.split("#", 1)[0])
                if (
                    not file_part
                    or is_heldout(file_part)
                    or LOCAL_ONLY.search(file_part)
                ):
                    continue
                base = REPO if file_part.startswith("/") else path.parent
                if not (base / file_part.lstrip("/")).exists():
                    findings.append(
                        Finding(RULE, rel, lineno, f"broken link -> {target}")
                    )
    return findings
