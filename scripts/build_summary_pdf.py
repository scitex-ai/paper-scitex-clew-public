#!/opt/venv-agent/bin/python
"""Build the single-PDF SciTeX/Clew experiment summary.

The operator cannot track the experiment piece-by-piece any more, so this
script renders ONE legible PDF that captures the state of the clew benchmark
as of the build time. Five sections (one per page):

1. Setup diagram          (engine / solvers / cohorts / loop, mpl boxes+arrows)
2. Results table + bar chart (cohorts A, B, C pass rates; per-capsule strip)
3. Failure analysis       (cohort B: per-mode counts, scitex vs plain)
4. Provenance value       (bix-17 + capsule-0238624 DAG renders)
5. Experiment conditions  (model / engine / versions / repo HEAD)

Constraints enforced (per task brief, see also CLAUDE.md):
  - scitex[plt] is BLOCKED on this SIF; we use matplotlib directly.
  - No pdflatex / pandoc; we use ``matplotlib.backends.backend_pdf.PdfPages``.
  - No graphviz / mermaid CLI; diagrams are drawn with ``Rectangle`` and
    ``FancyArrowPatch`` (see ``scripts/_build_summary/_common.py``).

This file is intentionally a thin orchestrator -- per-section renderers live in
``scripts/_build_summary/_{setup,results,failures,provenance,conditions}.py``
so each piece stays under the project 512-line ceiling.

Re-run::

    /opt/venv-agent/bin/python scripts/build_summary_pdf.py [--out PATH]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import matplotlib

matplotlib.use("Agg")  # force headless backend before any pyplot import elsewhere

from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

# scripts/_build_summary is colocated with this script
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from _build_summary import (  # noqa: E402
    _common,
    _conditions,
    _failures,
    _provenance,
    _results,
    _setup,
)


# Repo-root anchor SSoT. `_HERE` above is a legitimate own-directory lookup
# for the sibling _build_summary package, but deriving REPO_ROOT from it by
# adding a parent hop is the same depth-counting defect in second-order form.
# NEVER count parents -- see scripts/_shared/_paths.py.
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

REPO_ROOT = project_root(__file__)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def build_pdf(
    out_path: Path,
    *,
    b_compare_path: Optional[Path] = _common.DEFAULT_B_COMPARE,
    a_compare_path: Optional[Path] = _common.DEFAULT_A_COMPARE,
    failure_modes: Optional[Dict[str, Dict[str, int]]] = None,
    repo: Path = REPO_ROOT,
    stable_copy: Optional[Path] = None,
) -> Path:
    """Render the 5-section PDF and return the output path.

    Parameters
    ----------
    out_path
        Where to write the timestamped PDF. Parent dirs are created.
    b_compare_path, a_compare_path
        Paths to cohort-B and cohort-A ``_arm_compare.json``. Pass ``None``
        to omit (the page renderers degrade gracefully).
    failure_modes
        Override for the cohort-B failure-mode counts. Defaults to the
        subagent-derived counts in ``_common.DEFAULT_FAILURE_MODES``.
    repo
        Repo root (used for ``git rev-parse HEAD``).
    stable_copy
        Optional second path; the PDF is copied here after writing.
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    b_compare = _common.safe_load_json(b_compare_path) if b_compare_path else None
    a_compare = _common.safe_load_json(a_compare_path) if a_compare_path else None
    if failure_modes is None:
        failure_modes = _common.DEFAULT_FAILURE_MODES

    repo_head = _common.git_head(repo)
    scitex_v = _common.pip_show_version("scitex")
    scitex_clew_v = _common.pip_show_version("scitex_clew")

    with PdfPages(str(out_path)) as pdf:
        _setup.render(pdf)
        _results.render(pdf, b_compare, a_compare)
        _failures.render(pdf, failure_modes)
        _provenance.render(pdf)
        _conditions.render(
            pdf,
            repo_head=repo_head,
            scitex_v=scitex_v,
            scitex_clew_v=scitex_clew_v,
        )

    if stable_copy is not None:
        stable_copy = Path(stable_copy)
        stable_copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out_path, stable_copy)

    return out_path


def default_out(repo: Path = REPO_ROOT) -> Path:
    return repo / "runs" / "summary" / f"experiment_summary_{_common.utc_now_iso()}.pdf"


def default_stable_copy(repo: Path = REPO_ROOT) -> Path:
    return repo / "docs" / "experiment_summary_latest.pdf"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "--out", type=Path, default=None,
        help="Output PDF path (default: runs/summary/experiment_summary_<UTC>.pdf)",
    )
    p.add_argument(
        "--b-compare", type=Path, default=_common.DEFAULT_B_COMPARE,
        help="Cohort-B _arm_compare.json (default: canonical solver path)",
    )
    p.add_argument(
        "--a-compare", type=Path, default=_common.DEFAULT_A_COMPARE,
        help="Cohort-A _arm_compare.json (default: canonical solver path)",
    )
    p.add_argument(
        "--failure-modes-json", type=Path, default=None,
        help="Override failure-mode counts (JSON: {'scitex': {...}, 'plain': {...}})",
    )
    p.add_argument(
        "--stable-copy", type=Path, default=None,
        help="Optional second path to copy the PDF to "
             "(default: docs/experiment_summary_latest.pdf)",
    )
    p.add_argument(
        "--no-stable-copy", action="store_true",
        help="Skip writing the stable docs/ copy",
    )
    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = _parse_args(argv)
    out = args.out or default_out()

    fm: Optional[Dict[str, Dict[str, int]]] = None
    if args.failure_modes_json is not None:
        fm = json.loads(args.failure_modes_json.read_text())

    stable: Optional[Path] = None
    if not args.no_stable_copy:
        stable = args.stable_copy or default_stable_copy()

    written = build_pdf(
        out,
        b_compare_path=args.b_compare,
        a_compare_path=args.a_compare,
        failure_modes=fm,
        stable_copy=stable,
    )
    print(f"wrote {written}  ({written.stat().st_size} bytes)")
    if stable is not None:
        print(f"stable copy: {stable}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
