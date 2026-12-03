"""Shared helpers for cohort scorers in scripts/calc_score.py.

Anything used by 2+ cohorts lives here: claims I/O, console rendering,
the shared-verify import shim, the natural-sort key, ``--capsules``
file reader, and the JSON-out writer.
"""

from __future__ import annotations

import importlib
import json
import re
import sys
from pathlib import Path
from typing import Any


# Repo-root anchor SSoT. NEVER count parent directories here (this used to
# be `parents[2]`) -- see scripts/_shared/_paths.py.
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
SHARED_VERIFY_DIR = REPO_ROOT / "scripts" / "cohorts" / "_shared" / "verify"

# Where the agent writes its submission, relative to /workdir.
# 2026-06-04: migrated from ``data/results/claims.json`` to
# ``submission/submission.json`` per operator brief msg 384/737
# (kaggle-convention submission/ dir; pairs with the read-only
# example + validator under ``workdir-example/submission/``). The
# constant name is kept (``CLAIMS_RELATIVE_PATH``) because the JSON
# body still has a ``claims`` list — the file is renamed, the
# wire shape is not.
CLAIMS_RELATIVE_PATH = Path("submission") / "submission.json"


def load_shared_verify_module(name: str):
    """Import ``scripts/cohorts/_shared/verify/<name>`` with sys.path fixup.

    The per-cohort scorer modules under ``_shared/verify/`` import their
    siblings (_claims, _constants, _numeric, _results, ...) by bare
    name, so we must put that dir on sys.path BEFORE importing them.
    Mirrors the shim in ``_shared/verify/verify.py`` and the prior art
    in ``tests/scripts/test_calc_score.py``.
    """
    if str(SHARED_VERIFY_DIR) not in sys.path:
        sys.path.insert(0, str(SHARED_VERIFY_DIR))
    return importlib.import_module(name)


def load_claims_blob(claims_path: Path) -> dict | None:
    """Tolerantly load a claims.json (returns None on missing/unreadable)."""
    try:
        with claims_path.open() as f:
            return json.load(f)
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return None


def extract_claims_list(blob: Any) -> list[dict]:
    """Flatten the agent's claims.json into ``[{question, answer}, ...]``."""
    if blob is None:
        return []
    if isinstance(blob, list):
        return [c for c in blob if isinstance(c, dict)]
    if not isinstance(blob, dict):
        return []
    for key in ("claims", "results", "answers"):
        v = blob.get(key)
        if isinstance(v, list):
            return [c for c in v if isinstance(c, dict)]
    return []


def natural_sort_key(s: str) -> list:
    """Split into (str, int) chunks for human-friendly ordering."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def load_explicit_capsules(path: str) -> list[str]:
    """Read a newline-delimited capsule list, skipping blanks and ``#`` comments."""
    out: list[str] = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            out.append(line)
    return out


def maybe_write_out(out_path_arg: str | None, report: dict) -> None:
    """If ``out_path_arg`` is non-empty, write the JSON report there + log to stderr."""
    if not out_path_arg:
        return
    out_path = Path(out_path_arg)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w") as f:
        json.dump(report, f, indent=2, default=str)
    print(f"\n[wrote] {out_path}", file=sys.stderr)


def render_console_report(
    cohort: str,
    eval_modes: list[str],
    arms: list[str],
    capsules: list[str],
    per_arm: dict[str, dict],
) -> str:
    """Render the side-by-side per-arm accuracy table to a string.

    Cohort-agnostic. Per-arm entries are expected to carry the keys
    ``per_capsule``, each of which has ``capsule``, ``n_questions``,
    ``n_pass``, and optionally ``n_pending``.
    """
    lines: list[str] = []
    lines.append(
        f"COHORT {cohort}  -  arm comparison  -  eval_modes={eval_modes}  -  capsules={len(capsules)}"
    )
    lines.append("")

    if not capsules:
        lines.append("(no capsules found — check --runs-root, --arms, and oracle paths)")
        return "\n".join(lines)

    cap_w = max([len("CAPSULE")] + [len(c) for c in capsules] + [len("TOTAL")])
    n_q_header = "N_Q"
    nstr_w = max(5, len(n_q_header))
    arm_cols = {arm: max(len(arm.upper()), 14) for arm in arms}

    def _fmt_cell(n_pass: int | None, n_q: int | None, n_pending: int | None) -> str:
        if n_q is None or n_q == 0:
            return "-/-   -"
        pct = (n_pass / n_q) * 100 if n_pass is not None else 0.0
        pend = f" P{n_pending}" if n_pending else ""
        return f"{n_pass}/{n_q} {pct:5.1f}%{pend}"

    header = f"{'CAPSULE':<{cap_w}} | {n_q_header:>{nstr_w}} | " + " | ".join(
        f"{arm.upper():<{arm_cols[arm]}}" for arm in arms
    )
    lines.append(header)
    lines.append("-" * len(header))

    n_total_by_arm = {arm: 0 for arm in arms}
    p_total_by_arm = {arm: 0 for arm in arms}
    pend_total_by_arm = {arm: 0 for arm in arms}
    n_q_total = 0
    for sid in capsules:
        first_entries = per_arm[arms[0]]["per_capsule"]
        entry = next((e for e in first_entries if e["capsule"] == sid), None)
        n_q = entry["n_questions"] if entry else 0
        n_q_total += n_q
        row_cells = []
        for arm in arms:
            arm_entries = per_arm[arm]["per_capsule"]
            ae = next((e for e in arm_entries if e["capsule"] == sid), None)
            n_pass = ae["n_pass"] if ae else 0
            n_q_a = ae["n_questions"] if ae else 0
            n_p_a = ae.get("n_pending", 0) if ae else 0
            n_total_by_arm[arm] += n_q_a
            p_total_by_arm[arm] += n_pass
            pend_total_by_arm[arm] += n_p_a
            row_cells.append(f"{_fmt_cell(n_pass, n_q_a, n_p_a):<{arm_cols[arm]}}")
        lines.append(f"{sid:<{cap_w}} | {n_q:>{nstr_w}} | " + " | ".join(row_cells))

    lines.append("-" * len(header))
    total_cells = [
        f"{_fmt_cell(p_total_by_arm[arm], n_total_by_arm[arm], pend_total_by_arm[arm]):<{arm_cols[arm]}}"
        for arm in arms
    ]
    lines.append(f"{'TOTAL':<{cap_w}} | {n_q_total:>{nstr_w}} | " + " | ".join(total_cells))
    return "\n".join(lines)
