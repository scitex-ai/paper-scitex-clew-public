"""Incident 11: a tracked compile output names a build-host path.

The flattened ``manuscript.tex`` / ``supplementary.tex``, the generated
``clew_rendered.tex`` and the other tracked files the compile writes or
inlines must not depend on the checkout that produced them. An absolute
home / scratch / temp / worktree path in them (2026-11-28: every
``\\clew@link`` named ``.worktrees/agent-<id>/...`` of the agent that last
registered claims; ``\\includegraphics`` and table ``\\input`` paths named
the compiling checkout; latexdiff headers named a mktemp file) breaks
reproducibility from a fresh clone, makes every rebuild in another checkout
rewrite tracked files, and leaks where the authors keep their files.

Scanned: every tracked ``.tex`` / ``.bib`` / ``.json`` / ``.txt`` file under
the writer's document directories (``00_shared``, ``01_manuscript``,
``02_supplementary``, ``03_revision``), which is everything the compile
writes or ``\\input``s, generated or not.
The vendored engine (``scripts/``, ``tests/``, ``src/`` ...) is code, not
output, and is not scanned.
"""

from __future__ import annotations

import re
import subprocess

from ._common import REPO, Finding, read_source

RULE = "local_paths"
WRITER = ".scitex/writer"
DOC_DIRS = ("00_shared", "01_manuscript", "02_supplementary", "03_revision")
#: What the compile reads or writes. Markdown/YAML under the document dirs is
#: engine documentation and configuration, not compile output.
TEXT_SUFFIXES = {".tex", ".bib", ".json", ".txt"}
#: Build-host path shapes. ``\\_`` and ``\\~`` cover LaTeX-escaped user names.
HOST_PATH = re.compile(
    r"(?:/home|/Users)/[\w.\\~-]+/"
    r"|/scratch/"
    r"|/root/"
    r"|(?<![\w.])/tmp/"
    r"|/run/user/\d+"
    r"|\.worktrees/"
)


def _tracked() -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-z", "--", WRITER],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    prefixes = tuple(f"{WRITER}/{d}/" for d in DOC_DIRS)
    return sorted(
        rel
        for rel in out.split("\0")
        if rel.startswith(prefixes) and "." + rel.rsplit(".", 1)[-1] in TEXT_SUFFIXES
    )


#: latexdiff comments quoting the PREVIOUS committed version (deleted text).
#: A path there was written by an earlier build and is shown being removed;
#: this build did not produce it, and it leaves the diff on the next commit.
DELETED_QUOTE = re.compile(r"%DIF < |%DIFDELCMD < ")


def _quoted_deletion(line: str, start: int) -> bool:
    quote = DELETED_QUOTE.search(line)
    return quote is not None and quote.start() < start


def scan(rel: str, text: str) -> list[Finding]:
    """One finding per line of ``text`` that names a build-host path."""
    findings = []
    for lineno, line in enumerate(text.splitlines(), 1):
        hit = HOST_PATH.search(line)
        if hit and not _quoted_deletion(line, hit.start()):
            findings.append(
                Finding(
                    RULE,
                    rel,
                    lineno,
                    f"build-host path {hit.group(0)!r}: name the file relative "
                    "to the project root (fix the producer, then recompile)",
                )
            )
    return findings


def check() -> list[Finding]:
    findings = []
    for rel in _tracked():
        path = REPO / rel
        if path.is_symlink() or not path.is_file():
            continue
        try:
            text = read_source(path)
        except UnicodeDecodeError:
            continue
        findings += scan(rel, text)
    return findings
