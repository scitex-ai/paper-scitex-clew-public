"""Incident 6: the build must not mutate tracked files; the PDF must be clean.

``snapshot`` records the content hash of every tracked file that differs from
HEAD (plus HEAD itself) BEFORE a build; ``compare`` re-reads it AFTER and
reports each tracked file the build changed. Files the engine is DESIGNED to
regenerate are listed in ``GENERATED`` and reported as such only when they
change; anything else (claims.json, a contents/*.tex, word counts outside
the list) is a mutation finding.

``deletions`` (rule ``build_deletion``, always an error) reports every
tracked file the build REMOVED, generated or not: a build may regenerate an
output but never delete one (incident 12: a failed diff compile deleted the
tracked supplementary_diff.pdf). ``missing_tracked`` is the same rule without
a snapshot: tracked files absent from the working tree, for ``make check``.

``pdf_findings`` runs ``pdftotext`` on the built PDFs and counts unresolved
claim placeholders, ``??`` references and TODO markers.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from pathlib import Path

from ._common import REPO, Finding

RULE = "build_mutation"
DELETION_RULE = "build_deletion"
PDF_RULE = "pdf_placeholders"
#: Tracked outputs the compile regenerates by design (relative to the repo).
GENERATED = (
    ".scitex/writer/00_shared/claims_rendered.tex",
    ".scitex/writer/00_shared/clew_rendered.tex",
    ".scitex/writer/00_shared/scitex_writer_version.tex",
    ".scitex/writer/01_manuscript/manuscript.tex",
    ".scitex/writer/01_manuscript/manuscript_diff.tex",
    ".scitex/writer/01_manuscript/manuscript.pdf",
    ".scitex/writer/01_manuscript/manuscript_diff.pdf",
    ".scitex/writer/02_supplementary/supplementary.tex",
    ".scitex/writer/02_supplementary/supplementary_diff.tex",
    ".scitex/writer/02_supplementary/supplementary.pdf",
    ".scitex/writer/02_supplementary/supplementary_diff.pdf",
    # Claim positions the engine (>= 2.45) writes beside each PDF.
    ".scitex/writer/01_manuscript/manuscript.pdf-anchors.json",
    ".scitex/writer/02_supplementary/supplementary.pdf-anchors.json",
)
GENERATED_PREFIXES = (
    ".scitex/writer/01_manuscript/contents/wordcounts/",
    ".scitex/writer/02_supplementary/contents/wordcounts/",
)
PDFS = (
    REPO / ".scitex" / "writer" / "01_manuscript" / "manuscript.pdf",
    REPO / ".scitex" / "writer" / "02_supplementary" / "supplementary.pdf",
)
PDF_MARKERS = {
    "claim placeholder": re.compile(r"\[claim:[^\]]*\]"),
    "unresolved reference": re.compile(r"\?\?"),
    "TODO marker": re.compile(r"\bTODO\b"),
}


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(REPO), *args], check=True, capture_output=True, text=True
    ).stdout


def _hash(path: Path) -> str:
    if not path.is_file():
        return "<missing>"
    data = path.read_bytes()  # stx-allow: STX-IO017 (hash only)
    return hashlib.sha256(data).hexdigest()


def is_generated(rel: str) -> bool:
    return rel in GENERATED or rel.startswith(GENERATED_PREFIXES)


def snapshot() -> dict[str, str]:
    """HEAD plus the hash of every tracked file (cheap: git's own index hash)."""
    state = {"HEAD": _git("rev-parse", "HEAD").strip()}
    for line in _git("ls-files", "-s").splitlines():
        meta, rel = line.split("\t", 1)
        state[rel] = meta.split()[1]
    for rel in _git("diff", "--name-only", "HEAD").splitlines():
        state[rel] = _hash(REPO / rel)
    return state


def compare(before: dict[str, str]) -> list[Finding]:
    """Tracked files whose content changed since ``before`` (same HEAD)."""
    if before.get("HEAD") != _git("rev-parse", "HEAD").strip():
        return [
            Finding(RULE, "HEAD", 0, "HEAD moved during the build; snapshot invalid")
        ]
    after = snapshot()
    findings = []
    for rel in sorted(set(before) | set(after)):
        if rel == "HEAD" or before.get(rel) == after.get(rel):
            continue
        kind = "regenerated (expected)" if is_generated(rel) else "MUTATED by the build"
        if not is_generated(rel):
            findings.append(Finding(RULE, rel, 0, f"tracked file {kind}"))
        else:
            print(f"{rel}: tracked file {kind}")
    return findings


def deletions(before: dict[str, str]) -> list[Finding]:
    """Tracked files present before the build and missing after it."""
    after = snapshot()
    return [
        Finding(DELETION_RULE, rel, 0, "tracked file DELETED by the build")
        for rel in sorted(before)
        if rel != "HEAD"
        and before[rel] != "<missing>"
        and after.get(rel, "<missing>") == "<missing>"
    ]


def missing_tracked() -> list[Finding]:
    """Tracked files absent from the working tree (``git ls-files --deleted``)."""
    return [
        Finding(DELETION_RULE, rel, 0, "tracked file missing from the working tree")
        for rel in _git("ls-files", "--deleted").splitlines()
        if rel
    ]


def pdf_pages(pdf: Path) -> list[str] | None:
    """Text of each page: ``pdftotext -layout``, else PyMuPDF, else None.

    PyMuPDF (``fitz``) ships with the pinned scitex-writer environment, so a
    host without poppler-utils still gets the check instead of a no-op."""
    if shutil.which("pdftotext") is not None:
        text = subprocess.run(
            ["pdftotext", "-layout", str(pdf), "-"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        return text.split("\f")
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return None
    with fitz.open(str(pdf)) as doc:
        return [page.get_text() for page in doc]


def pdf_findings(pdfs: tuple[Path, ...] = PDFS) -> list[Finding]:
    findings = []
    for pdf in pdfs:
        rel = str(pdf.relative_to(REPO))
        if not pdf.is_file():
            findings.append(Finding(PDF_RULE, rel, 0, "PDF not built"))
            continue
        pages = pdf_pages(pdf)
        if pages is None:
            return [
                Finding(
                    PDF_RULE,
                    "pdftotext",
                    0,
                    "no PDF text extractor: install poppler-utils or PyMuPDF",
                )
            ]
        for page_no, page in enumerate(pages, 1):
            for name, pat in PDF_MARKERS.items():
                for hit in pat.finditer(page):
                    findings.append(
                        Finding(
                            PDF_RULE, rel, page_no, f"{name} {hit.group(0)!r} (page)"
                        )
                    )
    return findings
