#!/usr/bin/env python3
"""Guard: no `/home/ywatanabe/` literal paths in the dataset-prep scripts.

The bespoke per-cohort `scripts/cohorts/<cohort>/dataset/` scripts were
retired 2026-06-13 (dataset prep moved to scitex-dataset; the live thin
callers are `scripts/dataset/*`, see the Makefile `data-*` targets), which
left the original glob matching NOTHING -- the guard passed vacuously. It
now scans `scripts/dataset/`. The dataset-preparation scripts must derive the project root from
`$PAPER_SCITEX_CLEW_ROOT` (with `$HOME/proj/paper-scitex-clew` fallback)
so the recipe is reproducible on any node. A regression in cohort B's
`build_inventory.py` previously hardcoded `/home/ywatanabe/proj/...`
and worked only on `bm043` (where a path symlink coincided), breaking
portability and the uniform-cohort-scaffolding goal.

This test fails if any script in `scripts/cohorts/*/dataset/` contains
the literal string `/home/ywatanabe/` outside a comment. Comment
mentions (e.g., historical notes, README-style preambles) are allowed
since they don't affect runtime behavior.

stdlib-only. Run via:
    python -m unittest tests.scripts.cohorts.dataset.test_no_hardcoded_paths
or directly:
    python tests/scripts/cohorts/dataset/test_no_hardcoded_paths.py
"""

from __future__ import annotations

import unittest
from pathlib import Path

FORBIDDEN = "/home/ywatanabe/"

# tests/scripts/cohorts/dataset/test_no_hardcoded_paths.py
# -> parents[4] is the repo root.
REPO_ROOT = Path(__file__).resolve().parents[4]
DATASET_GLOB = "scripts/dataset/*"


def _strip_comment(line: str, suffix: str) -> str:
    """Return the code portion of `line` for a given comment marker.

    `#` for python/shell, `//` could be added if ever needed. Treats the
    first occurrence of the marker as the start of a comment. This is a
    deliberately simple heuristic (does not handle `#` inside string
    literals) — sufficient for our scripts, which never embed `#` inside
    quoted strings adjacent to a path. The cost of a false positive is
    only that we'd ask the author to use a different comment placement.
    """
    idx = line.find(suffix)
    return line if idx < 0 else line[:idx]


def _comment_marker_for(path: Path) -> str:
    if path.suffix == ".py":
        return "#"
    if path.suffix == ".sh":
        return "#"
    # Default to "#" (covers .yaml too if any ever land here).
    return "#"


class TestNoHardcodedPaths(unittest.TestCase):

    def test_dataset_dir_has_the_live_prep_scripts(self):
        """Sanity: the glob finds the scripts the Makefile `data-*` targets run."""
        names = {p.name for p in REPO_ROOT.glob(DATASET_GLOB)}
        self.assertLessEqual({"prepare_cohorts.sh", "prepare_all_cohorts.sh"}, names)

    def test_no_hardcoded_home_path_in_code(self):
        """Every .py/.sh script under scripts/dataset/ must not
        reference `/home/ywatanabe/` outside a comment."""
        offenders: list[tuple[str, int, str]] = []
        files = sorted(REPO_ROOT.glob(DATASET_GLOB))
        for p in files:
            if p.suffix not in (".py", ".sh"):
                continue
            marker = _comment_marker_for(p)
            for lineno, raw in enumerate(
                p.read_text(errors="replace").splitlines(), start=1
            ):
                code = _strip_comment(raw, marker)
                if FORBIDDEN in code:
                    offenders.append((str(p.relative_to(REPO_ROOT)), lineno, raw))

        if offenders:
            msg = (
                f"Found {len(offenders)} hardcoded `{FORBIDDEN}` "
                "reference(s) in cohort dataset scripts (outside "
                "comments). Use `$PAPER_SCITEX_CLEW_ROOT` (with "
                "`$HOME/proj/paper-scitex-clew` fallback) or "
                "`Path(__file__).resolve().parents[N]` instead.\n"
                + "\n".join(f"  {fp}:{ln}: {line}" for fp, ln, line in offenders)
            )
            self.fail(msg)


if __name__ == "__main__":
    unittest.main()

# EOF
