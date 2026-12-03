"""Path / env resolution helpers for the verifier."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Repo-root anchor SSoT. NEVER count parent directories here -- see
# scripts/_shared/_paths.py for the rule and the incident behind it.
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


def _repo_root() -> Path:
    """Project root, env-overridable.

    Delegates to the repo-wide SSoT (``scripts/_shared/_paths.py``), which
    honours ``$PAPER_SCITEX_CLEW_ROOT`` and otherwise searches UPWARD for a
    project marker. This used to read ``parents[4]`` -- "four levels up from
    this file" -- which is a fact about this file's depth, not about the
    project, and breaks silently the moment the file moves.
    """
    return project_root(__file__)


def _oracle_root() -> Path:
    """Operator-private oracle directory root, env-overridable.

    Defaults to ``$HOME/.scitex/oracles``.
    """
    return Path(
        os.environ.get(
            "SCITEX_ORACLES_ROOT",
            str(Path.home() / ".scitex" / "oracles"),
        )
    )


def _default_runs_root(cohort_letter: str) -> Path:
    """Default per-cohort runs root (``<repo>/runs/cohort_<lower>/``)."""
    return _repo_root() / "runs" / f"cohort_{cohort_letter.lower()}"
