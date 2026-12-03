"""Incident 1: numeric literals typed into manuscript prose.

Every result number in the paper must come from a script output through
``\\vclaim{<id>}`` (claims.json). This scans the BUILT documents (the
compiled ``manuscript.tex`` / ``supplementary.tex``, i.e. exactly what the
PDF contains) and reports each numeric literal left in the body after the
allowed contexts are removed:

* ``\\vclaim`` / ``\\stxclaim`` cites;
* labels, refs and citations (``\\label``, ``\\ref``, ``\\eqref``, ``\\cite*``, ...);
* file and link arguments (``\\input``, ``\\includegraphics``, ``\\url``, ...);
* unit-only macros (``\\si``, ``\\unit``) and TeX lengths (``2mm``, ``0.5\\textwidth``);
* optional ``[...]`` arguments of control words;
* display-math environments (equation numbering lives there);
* comments and the preamble.

A token glued to a letter, a hyphen or a dot (``SHA-256``, ``E2``, ``v2.44``)
is an identifier, not a literal. Findings are attributed to the content file
named by the compiled document's ``% File:`` markers.
"""

from __future__ import annotations

import re
from pathlib import Path

from ._common import REPO, Finding, read_source

RULE = "numbers_in_prose"
WRITER = REPO / ".scitex" / "writer"
BUILT = (
    WRITER / "01_manuscript" / "manuscript.tex",
    WRITER / "02_supplementary" / "supplementary.tex",
)

#: Front-matter files (addresses, ORCIDs, dates) carry no result numbers.
METADATA = {"authors.tex", "title.tex", "keywords.tex", "journal_name.tex"}
_ARG = r"\{[^{}]*\}"
_SKIP_ENVS = (
    "equation", "equation*", "align", "align*", "gather", "gather*",
    "multline", "multline*", "eqnarray", "eqnarray*", "displaymath",
    "verbatim", "lstlisting", "minted",
)  # fmt: skip
_DROP_ARG_CMDS = (
    "vclaim", "stxclaim", "label", "ref", "eqref", "autoref", "cref", "Cref",
    "pageref", "nameref", "cite", "citep", "citet", "citealp", "citeauthor",
    "citeyear", "nocite", "input", "include", "includegraphics", "url", "href",
    "hypersetup", "pdfbookmark", "begin", "end", "si", "unit", "hspace",
    "vspace", "setlength", "addtolength", "setcounter", "addtocounter",
    "color", "textcolor", "definecolor", "includepdf", "bibliography",
    "bibliographystyle", "graphicspath", "linenumbers", "fontsize",
)  # fmt: skip
_DROP = [
    re.compile(
        r"\\(?:" + "|".join(_DROP_ARG_CMDS) + r")\*?(?:\[[^\]]*\])*(?:" + _ARG + r")+"
    ),
    re.compile(r"\\[A-Za-z]+\*?\[[^\]]*\]"),  # optional args of any control word
    re.compile(r"\d*\.?\d+\s*\\(?:text|line|column|paper)(?:width|height)"),
    re.compile(r"\d*\.?\d+\s*(?:pt|mm|cm|em|ex|in|bp|sp)\b"),
    re.compile(r"\\\\\[[^\]]*\]"),  # \\[2pt]
    re.compile(r"\\\[.*?\\\]"),  # inline display math \[...\]
]
_NUMBER = re.compile(r"(?<![\w.\-\\/#@])\d+(?:[.,]\d+)*(?![\w.\-]?\w)")
_COMMENT = re.compile(r"(?<!\\)%.*")
_FILE_MARK = re.compile(r"^% File: \./(.+?)\s*$")


def _strip(line: str) -> str:
    code = _COMMENT.sub("", line)
    for pat in _DROP:
        code = pat.sub(" ", code)
    return code


def scan_text(text: str, default_path: str) -> list[Finding]:
    """Findings for one compiled document's text."""
    findings: list[Finding] = []
    in_body = False
    skip_env: str | None = None
    source, base = default_path, 0
    for lineno, line in enumerate(text.splitlines(), 1):
        mark = _FILE_MARK.match(line)
        if mark:
            source, base = f".scitex/writer/{mark.group(1)}", lineno + 1
            continue
        if not in_body:
            in_body = "\\begin{document}" in _COMMENT.sub("", line)
            continue
        if "\\end{document}" in line:
            break
        if source.rsplit("/", 1)[-1] in METADATA:
            continue
        if skip_env:
            if f"\\end{{{skip_env}}}" in line:
                skip_env = None
            continue
        env = re.search(r"\\begin\{([^}]+)\}", _COMMENT.sub("", line))
        if env and env.group(1) in _SKIP_ENVS:
            if f"\\end{{{env.group(1)}}}" not in line:
                skip_env = env.group(1)
            continue
        for match in _NUMBER.finditer(_strip(line)):
            where = lineno - base if base else lineno
            findings.append(
                Finding(
                    RULE,
                    source,
                    where,
                    f"literal {match.group(0)!r} outside \\vclaim "
                    f"(built {default_path}:{lineno})",
                )
            )
    return findings


def check(paths: list[Path] | None = None) -> list[Finding]:
    findings: list[Finding] = []
    for path in paths or BUILT:
        if path.is_file():
            rel = str(path.resolve().relative_to(REPO))
            findings.extend(scan_text(read_source(path), rel))
    return findings
