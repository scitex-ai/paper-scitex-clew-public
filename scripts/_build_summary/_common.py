"""Shared helpers for the summary-PDF page renderers.

Holds:
  * matplotlib primitives (rounded box, arrow) used across diagrams
  * tiny utilities (UTC timestamp, git HEAD, JSON loader, pip version probe)
  * canonical constants (default _arm_compare.json paths, failure-mode defaults)

Kept stdlib + matplotlib only -- no scitex[plt] (BLOCKED on this SIF).
"""

from __future__ import annotations

import datetime as _dt
import json
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from matplotlib.patches import FancyArrowPatch, FancyBboxPatch


# ---------------------------------------------------------------------------
# Canonical data sources (operator-confirmed paths)
# ---------------------------------------------------------------------------

DEFAULT_B_COMPARE = Path(
    "/data/scratch/projects/punim0264/ywatanabe/clew_runs/B/_arm_compare.json"
)
DEFAULT_A_COMPARE = Path(
    "/data/scratch/projects/punim0264/clew_runs/A/_arm_compare.json"
)

# Failure-mode counts from the cohort-B failure-analysis subagent.
# Sum per arm = 54 (full BixBench capsule pool).
DEFAULT_FAILURE_MODES = {
    "scitex": {
        "Max-turns timeout": 16,
        "Context window exceeded": 6,
        "Partial / wrong content": 10,
        "Scitex regression (over-explanation)": 4,
        "Success": 18,
    },
    "plain": {
        "Max-turns timeout": 4,
        "Context window exceeded": 0,
        "Partial / wrong content": 10,
        "Scitex regression (over-explanation)": 0,
        "Success": 40,
    },
}

FAILURE_MODE_ONELINERS = {
    "Max-turns timeout": "Hit --max-turns 60 before claims.json emitted (token starvation).",
    "Context window exceeded": "Conversation exceeded 131K-token YaRN limit mid-run.",
    "Partial / wrong content": "Agent emitted claims but value disagreed with oracle.",
    "Scitex regression (over-explanation)": (
        "Verbose answer ('approximately normal ...') vs oracle 'Normal'."
    ),
    "Success": "Claim matched oracle under str_verifier.",
}

MODE_PALETTE = {
    "Max-turns timeout": "#E8710A",
    "Context window exceeded": "#D93025",
    "Partial / wrong content": "#F9AB00",
    "Scitex regression (over-explanation)": "#A142F4",
    "Success": "#1E8E3E",
}


# ---------------------------------------------------------------------------
# matplotlib primitives
# ---------------------------------------------------------------------------


def box(ax, x, y, w, h, text, *, fc="#E8F0FE", ec="#1A73E8", fontsize=8):
    """Draw a labelled rounded-corner box on ``ax``."""
    bb = FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.02,rounding_size=0.04",
        linewidth=1.2,
        edgecolor=ec,
        facecolor=fc,
    )
    ax.add_patch(bb)
    ax.text(
        x + w / 2, y + h / 2, text,
        ha="center", va="center", fontsize=fontsize, wrap=True,
    )


def arrow(ax, x1, y1, x2, y2, *, color="#444", lw=1.2, style="-|>"):
    ax.add_patch(FancyArrowPatch(
        (x1, y1), (x2, y2),
        arrowstyle=style,
        mutation_scale=12,
        linewidth=lw,
        color=color,
    ))


def dag_box(ax, x, y, w, h, title, subtitle="", *, fc="#E8F0FE", ec="#1A73E8"):
    """Two-line box for DAG nodes (title + italic subtitle)."""
    box(ax, x, y, w, h, "", fc=fc, ec=ec)  # background only
    ax.text(x + w / 2, y + h * 0.62, title,
            ha="center", va="center", fontsize=8.5, fontweight="bold")
    if subtitle:
        ax.text(x + w / 2, y + h * 0.28, subtitle,
                ha="center", va="center", fontsize=7, style="italic", color="#444")


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


def utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def utc_now_human() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def git_head(repo: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
        )
        return out.decode().strip()
    except Exception:
        return "unknown"


def safe_load_json(path: Optional[Path]) -> Optional[Dict[str, Any]]:
    if path is None:
        return None
    try:
        return json.loads(Path(path).read_text())
    except Exception:
        return None


def pip_show_version(pkg: str, python: str = "/opt/venv-agent/bin/python") -> str:
    try:
        out = subprocess.check_output(
            [python, "-c",
             f"import {pkg}; print(getattr({pkg},'__version__','unknown'))"],
            stderr=subprocess.DEVNULL,
        )
        return out.decode().strip()
    except Exception:
        return "unknown"
