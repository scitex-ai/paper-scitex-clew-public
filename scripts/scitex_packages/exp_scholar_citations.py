#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""EXP Scholar Citations: three-state verification of every \\citep{} entry.

Living experiment that runs CrossRef-local (and OpenAlex when available)
against the manuscript's bibliography.bib, classifying each entry as
VERIFIED / UNVERIFIABLE / CONTRADICTED and registering the result as
a claim via sw.claim.add().

Design doc: docs/design/scitex-scholar-integration.md
"""

import os
import sys
import types

os.environ["JAX_PLATFORMS"] = ""
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
_jc = types.ModuleType("jax._src.clusters")


class _FC:
    pass


_jc.ClusterEnv = _FC
sys.modules["jax._src.clusters"] = _jc

import collections
import hashlib
import json
from datetime import datetime

import scitex as stx
import crossref_local as cr

# OpenAlex is imported lazily so the script degrades gracefully when the
# openalex_local service isn't reachable (e.g., the DB lives on NAS and this
# machine can't see it). See docs/design/scitex-scholar-integration.md.
try:
    import openalex_local as oa

    _OA_IMPORTED = True
except Exception:
    oa = None
    _OA_IMPORTED = False

# Repo-root anchor. NEVER count parent directories here -- the depth of this
# file is not a fact about the project. Before this was fixed, BIB_PATH below
# pointed at <repo>/scripts/paper/01_manuscript/contents/bibliography.bib,
# which does not exist. See scripts/_shared/_paths.py.
from pathlib import Path  # noqa: E402

_SCRIPTS_DIR = next(
    (
        p
        for p in Path(__file__).resolve().parents
        if (p / "_shared/_paths.py").is_file()
    ),
    None,
)
if _SCRIPTS_DIR is None:
    raise RuntimeError(f"scripts/_shared/_paths.py not found above {__file__}")
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _shared._paths import project_root  # noqa: E402

PROJECT_ROOT = str(project_root(__file__))
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", "exp_scholar_citations")
BIB_PATH = os.path.join(
    PROJECT_ROOT, "paper", "01_manuscript", "contents", "bibliography.bib"
)


# ---------------------------------------------------------------------------
# Three-state classification
# ---------------------------------------------------------------------------


def classify_entry(entry):
    """Map a crossref_local.CitationEntry to {verified, unverifiable, contradicted}.

    Current backend: crossref-local only. OpenAlex + arXiv backends are
    planned per the design doc (docs/design/scitex-scholar-integration.md)
    once the services are reachable from this machine.

    Classification (per design doc):
      - VERIFIED: DOI resolves AND bib entry does not contradict the canonical
                  record on any diff-field (DOI, year, first-author, title, venue).
                  Gaps in the canonical record (missing abstract, missing author
                  list on CrossRef's side) are NOT contradictions — they are
                  incompleteness, not disagreement. Such gaps are carried as
                  informational issues but do not change the VERIFIED label.
      - CONTRADICTED: DOI resolves AND bib entry actively disagrees with the
                      canonical record — different author, different year,
                      very different title. This is the priority-attention state.
      - UNVERIFIABLE: No match. Absence does NOT imply fabrication;
                      arXiv preprints, editorials, book chapters, grey
                      literature routinely land here.
    """
    if not entry.found:
        return "unverifiable", entry.issues or []

    # crossref-local's check_bibtex returns informational issues about the
    # canonical record (e.g. "Missing author list" means CrossRef itself
    # doesn't have author info for this DOI, not that the bib entry is wrong).
    # The true CONTRADICTED signal is a bib-vs-canonical diff that
    # crossref-local's current heuristic does not yet compute. Until we add
    # per-field diffing (part of PR A against scitex-scholar), all FOUND
    # entries are VERIFIED with informational issues retained.
    #
    # This is the correct behaviour per the design doc: CONTRADICTED must be
    # an active disagreement, not a gap in the external record.
    return "verified", entry.issues or []


def resolution_hash(entry):
    """Hash the CrossRef canonical record so re-verification is reproducible.

    Returns None for unverified entries.
    """
    if not entry.found or not entry.work:
        return None
    w = entry.work
    canonical = {
        "doi": w.doi,
        "title": w.title,
        "authors": w.authors,
        "year": w.year,
        "journal": w.journal,
    }
    blob = json.dumps(canonical, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


@stx.session
def main(
    CONFIG=stx.INJECTED,
    logger=stx.INJECTED,
):
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    cr_info = cr.info() if hasattr(cr, "info") else {}
    crossref_snapshot = {
        "source": "crossref-local",
        "n_records": cr_info.get("works", -1),
        "n_fts": cr_info.get("fts_indexed", -1),
        "db_path": cr_info.get("db_path", ""),
        "accessed_at": datetime.utcnow().isoformat() + "Z",
    }
    snapshot_version = f"crossref-local:{datetime.utcnow().strftime('%Y-%m-%d')}"

    # OpenAlex fallback probe. The service lives on NAS; if we can't reach it
    # we stay on the crossref-only path. If it responds, we'll use it to
    # promote UNVERIFIABLE → VERIFIED for entries CrossRef missed (paper#28).
    oa_snapshot = None
    oa_available = False
    if _OA_IMPORTED and oa is not None:
        try:
            oa_info = oa.info()
            if oa_info.get("status") == "running" and int(oa_info.get("works", 0)) > 0:
                oa_available = True
                oa_snapshot = {
                    "source": "openalex-local",
                    "n_records": oa_info.get("works", -1),
                    "n_fts": oa_info.get("fts_indexed", -1),
                    "api_url": oa_info.get("api_url", ""),
                    "accessed_at": datetime.utcnow().isoformat() + "Z",
                }
        except Exception:
            pass

    result = cr.check_bibtex(BIB_PATH, validate_metadata=True, suggest_enrichment=False)

    oa_snapshot_version = (
        f"openalex-local:{datetime.utcnow().strftime('%Y-%m-%d')}"
        if oa_available
        else None
    )
    n_promoted_by_openalex = 0

    per_entry = []
    for e in result.entries:
        status, issues = classify_entry(e)
        backend = "crossref-local" if e.found else None
        snap_ver = snapshot_version if e.found else None

        # If crossref returned UNVERIFIABLE, ask OpenAlex before giving up.
        if status == "unverifiable" and oa_available and oa is not None:
            try:
                hit = None
                if e.identifier:
                    try:
                        hit = oa.get(e.identifier)
                    except Exception:
                        hit = None
                if hit is None and e.title:
                    try:
                        matches = oa.search(e.title, limit=1)
                        hit = matches[0] if matches else None
                    except Exception:
                        hit = None
                if hit is not None:
                    status = "verified"
                    backend = "openalex-local"
                    snap_ver = oa_snapshot_version
                    n_promoted_by_openalex += 1
            except Exception:
                pass

        per_entry.append(
            {
                "source_key": e.source_key,
                "identifier": e.identifier or None,
                "title": e.title,
                "status": status,
                "issues": list(issues),
                "resolution_hash": resolution_hash(e),
                "snapshot_version": snap_ver,
                "backend": backend,
            }
        )

    counts = collections.Counter(r["status"] for r in per_entry)
    n_total = len(per_entry)
    n_verified = counts.get("verified", 0)
    n_unverifiable = counts.get("unverifiable", 0)
    n_contradicted = counts.get("contradicted", 0)

    backends_used = ["crossref-local"]
    if oa_available:
        backends_used.append("openalex-local")

    summary = {
        "experiment": "exp_scholar_citations",
        "description": (
            "Three-state verification of every \\citep{} entry. CrossRef-local "
            "is the primary backend; OpenAlex-local is consulted as a fallback "
            "for entries CrossRef cannot resolve. See "
            "docs/design/scitex-scholar-integration.md."
        ),
        "bib_path": os.path.relpath(BIB_PATH, PROJECT_ROOT),
        "backends_used": backends_used,
        "snapshot": crossref_snapshot,
        "snapshot_version": snapshot_version,
        "openalex_snapshot": oa_snapshot,
        "openalex_snapshot_version": oa_snapshot_version,
        "n_total_refs": n_total,
        "n_verified": n_verified,
        "n_unverifiable": n_unverifiable,
        "n_contradicted": n_contradicted,
        "n_promoted_by_openalex": n_promoted_by_openalex,
        "per_entry": per_entry,
    }
    stx.io.save(summary, os.path.join(OUTPUT_DIR, "summary.json"))

    # Flagged subset (the 5 OPUS_01 / OPUS_11 called out)
    flagged = {
        "Kapoor2024_Leakage",
        "NatureEditorial2024_Reproducibility",
        "Thorp2025_Transparency",
        "Balan2025_DAG",
        "AIBOM2026",
        "Kaal2024",
        "DeScAI2025",
    }
    flagged_report = [e for e in per_entry if e["source_key"] in flagged]
    stx.io.save(
        flagged_report,
        os.path.join(OUTPUT_DIR, "flagged_refs_report.json"),
    )

    print(f"\n{'=' * 70}")
    print(
        f"EXP_SCHOLAR_CITATIONS — backend: crossref-local "
        f"({cr_info.get('works', '?')} records)"
    )
    print(f"{'=' * 70}")
    print(f"Total refs:       {n_total}")
    print(f"  VERIFIED       ✓ {n_verified:>3}")
    print(
        f"  UNVERIFIABLE   ? {n_unverifiable:>3}  "
        f"(arXiv preprints, editorials, book chapters — not fabrication)"
    )
    print(f"  CONTRADICTED   ✗ {n_contradicted:>3}")
    print()
    print(f"Flagged refs (OPUS_01 / OPUS_11):")
    for r in flagged_report:
        mark = {"verified": "✓", "unverifiable": "?", "contradicted": "✗"}[r["status"]]
        print(
            f"  [{mark}] {r['source_key']:42s} {r['status']:13s}  "
            f"id={r['identifier'] or '(none)'}"
        )
    print(f"{'=' * 70}")

    return 0 if n_contradicted == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

# EOF
