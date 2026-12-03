#!/opt/venv-agent/bin/python
"""Arm-comparison scorer for cohorts A (CORE-Bench), B (BixBench), C (BioMysteryBench).

Reads each arm's per-capsule ``claims.json`` from a runs root, looks up
the ground-truth in the per-cohort oracle, applies the cohort's scoring
rules, and prints a side-by-side per-arm accuracy report on the
configured capsule set.

Per-cohort dispatch
-------------------
- Cohort B keeps its standalone, inlined ``str_verifier`` (mirrors
  ``scripts/cohorts/_shared/verify/_score_b.py::_score_b_str``; parity
  asserted by ``tests/scripts/test_calc_score.py::TestParity``). This
  is the most common cohort and the fast path is kept inlined so the
  operator's top-level scorer stays self-contained.
- Cohorts A and C DELEGATE to the per-cohort verifier modules under
  ``scripts/cohorts/_shared/verify/_score_{a,c}.py``. The
  ``CapsuleResult`` returned by each is converted into this script's
  flat per-arm report shape so the operator sees the same columns
  across all three cohorts.

This file is intentionally a thin orchestrator; the per-cohort logic
lives in the ``scripts/_calc_score/`` sibling package so each piece
stays under the 512-line ceiling.

Examples
--------
::

    python scripts/calc_score.py --cohort B \\
        --runs-root /data/scratch/.../clew_runs/B --arms scitex plain \\
        --auto-discover --eval-modes str_verifier \\
        --out runs/cohort_b/_arm_compare.json

    python scripts/calc_score.py --cohort A \\
        --runs-root /data/scratch/.../clew_runs/A --arms scitex plain \\
        --auto-discover --out runs/cohort_a/_arm_compare.json

    python scripts/calc_score.py --cohort C \\
        --runs-root /data/scratch/.../clew_runs/C --arms scitex plain \\
        --auto-discover --out runs/cohort_c/_arm_compare.json
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# Make `from _calc_score.<x> import ...` resolve when this file is run
# directly (``python scripts/calc_score.py``) and when it's loaded by
# tests via ``importlib.util.spec_from_file_location``.
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

# Repo-root anchor SSoT. `_SCRIPTS_DIR` above is a legitimate own-directory
# lookup, but _REPO_ROOT below used to be derived from it by adding a parent
# hop -- the same depth-counting defect in second-order form.
# NEVER count parents; see scripts/_shared/_paths.py.
from _shared._paths import project_root as _project_root  # noqa: E402

from _calc_score._common import (  # noqa: E402
    CLAIMS_RELATIVE_PATH,
    load_claims_blob as _load_claims_blob,
    load_explicit_capsules as _load_explicit_capsules,
    extract_claims_list as _extract_claims_list,
    maybe_write_out as _maybe_write_out,
    natural_sort_key as _natural_sort_key,
    render_console_report,
)
from _calc_score._metrics import (  # noqa: E402
    classify_outcome,
    collect_per_question_for_metrics,
    compute_3way,
    render_metrics_table,
)
from _calc_score._cohort_a import (  # noqa: E402
    CAPSULE_ID_RE as _CAPSULE_ID_RE,
    arm_claims_path_a as _arm_claims_path_a,
    discover_capsules_for_arm_a as _discover_capsules_for_arm_a,
    normalize_capsule_a_id as _normalize_capsule_a_id,
    resolve_capsules_a,
    score_arm_a,
)
from _calc_score._cohort_b import (  # noqa: E402
    BIX_ID_RE as _BIX_ID_RE,
    arm_claims_path as _arm_claims_path,
    discover_capsules_for_arm as _discover_capsules_for_arm,
    find_claim_answer as _find_claim_answer,
    load_oracle as _load_oracle,
    normalize_bix_id as _normalize_bix_id,
    normalize_numeric_string as _normalize_numeric_string,
    oracle_questions_by_short_id as _oracle_questions_by_short_id,
    resolve_capsules,
    score_arm,
    score_b_str as _score_b_str,
    to_float as _to_float,
)
from _calc_score._cohort_c import (  # noqa: E402
    PROBLEM_ID_RE as _PROBLEM_ID_RE,
    arm_claims_path_c as _arm_claims_path_c,
    discover_capsules_for_arm_c as _discover_capsules_for_arm_c,
    load_cohort_c_oracle_map as _load_cohort_c_oracle_map,
    normalize_problem_id as _normalize_problem_id,
    resolve_capsules_c,
    score_arm_c,
)


# ---------------------------------------------------------------------------
# Defaults (per cohort)
# ---------------------------------------------------------------------------

DEFAULT_RUNS_ROOT_A = "/data/scratch/projects/punim0264/ywatanabe/clew_runs/A"
DEFAULT_RUNS_ROOT_B = "/data/scratch/projects/punim0264/ywatanabe/clew_runs/B"
DEFAULT_RUNS_ROOT_C = "/data/scratch/projects/punim0264/ywatanabe/clew_runs/C"

_ORACLES_ROOT = Path.home() / ".scitex" / "oracles"
DEFAULT_ORACLE_DIR_A = _ORACLES_ROOT / "cohort_a_corebench"
DEFAULT_ORACLE_PATH = _ORACLES_ROOT / "cohort_b_bixbench" / "BixBench.jsonl"
DEFAULT_ORACLE_DIR_C = _ORACLES_ROOT / "cohort_c_biomysterybench"

# Modern scitex-dataset cohort-A oracle (JSONL), shipped in-repo. Preferred
# over the legacy ~/.scitex/oracles dir when present.
_REPO_ROOT = _project_root(__file__)  # marker search; NEVER a parent count
DATASET_ORACLE_A = (_REPO_ROOT / ".scitex" / "dataset" / "ai-for-science"
                    / "corebench" / "eval" / "answers.jsonl")


def _resolve_oracle_a(override: str | None) -> Path:
    """Resolve the cohort-A oracle path.

    Prefers, in order: an explicit ``--oracle`` override (file or dir),
    the modern in-repo dataset ``answers.jsonl``, then the legacy
    ``~/.scitex/oracles/cohort_a_corebench`` directory. ``_load_cohort_a_oracle``
    handles both the JSONL and legacy-list shapes.
    """
    if override:
        return Path(override)
    if DATASET_ORACLE_A.is_file():
        return DATASET_ORACLE_A
    return DEFAULT_ORACLE_DIR_A

DEFAULT_ARMS = ("scitex", "plain")
DEFAULT_EVAL_MODES = ("str_verifier",)        # cohort B (kept for back-compat)
DEFAULT_EVAL_MODES_B = ("str_verifier",)
DEFAULT_EVAL_MODES_A = ("numeric", "string_equality", "set_equality")
DEFAULT_EVAL_MODES_C = ("rubric",)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="calc_score",
        description="Arm-comparison scorer for cohorts A, B, C.",
    )
    p.add_argument("--cohort", default="B", choices=["A", "B", "C"],
                   help="Cohort to score (default: B).")
    # --runs-root, --oracle, --eval-modes are resolved POST-parse per cohort
    # so the user-visible defaults match the chosen cohort.
    p.add_argument("--runs-root",
                   help="Runs root containing per-arm subdirs. "
                        "Defaults per cohort: "
                        f"A=$CLEW_RUNS_ROOT_A|{DEFAULT_RUNS_ROOT_A}, "
                        f"B=$CLEW_RUNS_ROOT_B|{DEFAULT_RUNS_ROOT_B}, "
                        f"C=$CLEW_RUNS_ROOT_C|{DEFAULT_RUNS_ROOT_C}.")
    p.add_argument("--arms", nargs="+", default=list(DEFAULT_ARMS),
                   help=f"Arm names to score side-by-side (default: {list(DEFAULT_ARMS)}).")
    p.add_argument("--capsules",
                   help="Path to a newline-delimited capsule list. If omitted, auto-discover.")
    p.add_argument("--auto-discover", action="store_true",
                   help="Auto-discover capsules common to all named arms with "
                        "oracle questions in --eval-modes (default when "
                        "--capsules is not set).")
    p.add_argument("--eval-modes", nargs="+",
                   help="Oracle eval_modes to score. Defaults per cohort: "
                        f"A={list(DEFAULT_EVAL_MODES_A)}, "
                        f"B={list(DEFAULT_EVAL_MODES_B)}, "
                        f"C={list(DEFAULT_EVAL_MODES_C)}.")
    p.add_argument("--oracle",
                   help="Override the oracle path. Default for B is the "
                        f"BixBench.jsonl at {DEFAULT_ORACLE_PATH}; for A/C "
                        "this is the oracle DIRECTORY under "
                        "~/.scitex/oracles/.")
    p.add_argument("--capsule-index",
                   help="Cohort A only: path to the for_solver index.jsonl "
                        "mapping run-dir names (capsule-001) to real "
                        "CORE-Bench ids (native_id). Defaults to the "
                        "for_solver/index.jsonl sibling of the oracle / "
                        "dataset root; falls back to submission task_ids.")
    p.add_argument("--out",
                   help="Path to write JSON report (in addition to console).")
    p.add_argument("--abstain-policy", choices=["union", "intersection"],
                   default="union",
                   help="When auto-discovering capsules across arms, "
                        "use the UNION of arms (default; required for "
                        "fair P/R/F1 — missing-arm contribution counted "
                        "as ABSTAIN) or the INTERSECTION (legacy, only "
                        "capsules present in every arm).")
    return p


def _resolve_runs_root(cohort: str, override: str | None) -> Path:
    if override:
        return Path(override)
    if cohort == "A":
        return Path(os.environ.get("CLEW_RUNS_ROOT_A", DEFAULT_RUNS_ROOT_A))
    if cohort == "C":
        return Path(os.environ.get("CLEW_RUNS_ROOT_C", DEFAULT_RUNS_ROOT_C))
    return Path(os.environ.get("CLEW_RUNS_ROOT_B", DEFAULT_RUNS_ROOT_B))


def _resolve_eval_modes(cohort: str, override: list[str] | None) -> list[str]:
    if override:
        return list(override)
    if cohort == "A":
        return list(DEFAULT_EVAL_MODES_A)
    if cohort == "C":
        return list(DEFAULT_EVAL_MODES_C)
    return list(DEFAULT_EVAL_MODES_B)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _attach_metrics(per_arm: dict[str, dict]) -> None:
    """Mutate each arm's dict in-place, adding a ``metrics`` block.

    The block is the 3-way breakdown + precision/recall/F1 computed
    from that arm's per-question records (flattened across capsules).
    Legacy keys (``n_pass``, ``n_fail``, ``n_pending``, ``n_questions``,
    ``accuracy``) are left untouched for backward-compat.
    """
    for info in per_arm.values():
        per_q = collect_per_question_for_metrics(info)
        info["metrics"] = compute_3way(per_q)


def _print_headline(per_arm: dict[str, dict]) -> None:
    """Print the HEADLINE METRICS table after the legacy per-capsule table."""
    print("")
    print(render_metrics_table(per_arm))


def _run_cohort_b(args, arms, eval_modes) -> int:
    runs_root = _resolve_runs_root("B", args.runs_root)
    oracle_path = Path(args.oracle) if args.oracle else DEFAULT_ORACLE_PATH

    oracle = _load_oracle(oracle_path)
    oracle_by_sid = _oracle_questions_by_short_id(oracle, eval_modes)

    explicit = _load_explicit_capsules(args.capsules) if args.capsules else None
    capsules = resolve_capsules(
        runs_root, arms, explicit, oracle_by_sid,
        policy=getattr(args, "abstain_policy", "union"),
    )

    per_arm = {arm: score_arm(runs_root, arm, capsules, oracle_by_sid) for arm in arms}
    _attach_metrics(per_arm)
    report = {
        "cohort": "B", "ts": _now_iso(),
        "runs_root": str(runs_root), "oracle": str(oracle_path),
        "arms": arms, "eval_modes": eval_modes,
        "abstain_policy": getattr(args, "abstain_policy", "union"),
        "capsules": capsules, "per_arm": per_arm,
    }
    print(render_console_report("B", eval_modes, arms, capsules, per_arm))
    _print_headline(per_arm)
    _maybe_write_out(args.out, report)
    return 0


def _run_cohort_a(args, arms, eval_modes) -> int:
    from _calc_score._common import load_shared_verify_module
    runs_root = _resolve_runs_root("A", args.runs_root)
    oracle_dir = _resolve_oracle_a(args.oracle)
    score_a_mod = load_shared_verify_module("_score_a")
    oracle = score_a_mod._load_cohort_a_oracle(oracle_dir)

    # Modern for_solver layout: map run-dir names (capsule-001) to real
    # CORE-Bench ids the oracle is keyed by. Empty {} => submission-parse
    # fallback inside the resolver (legacy layout is an identity no-op).
    from _calc_score._cohort_a import load_capsule_index as _load_capsule_index
    capsule_index = _load_capsule_index(
        oracle_dir, getattr(args, "capsule_index", None))

    explicit = _load_explicit_capsules(args.capsules) if args.capsules else None
    capsules = resolve_capsules_a(
        runs_root, arms, explicit, oracle,
        policy=getattr(args, "abstain_policy", "union"),
        capsule_index=capsule_index,
    )

    per_arm = {arm: score_arm_a(runs_root, arm, capsules, oracle, eval_modes,
                                capsule_index=capsule_index)
               for arm in arms}
    _attach_metrics(per_arm)
    report = {
        "cohort": "A", "ts": _now_iso(),
        "runs_root": str(runs_root), "oracle": str(oracle_dir),
        "arms": arms, "eval_modes": eval_modes,
        "abstain_policy": getattr(args, "abstain_policy", "union"),
        "capsules": capsules, "per_arm": per_arm,
    }
    print(render_console_report("A", eval_modes, arms, capsules, per_arm))
    _print_headline(per_arm)
    _maybe_write_out(args.out, report)
    return 0


def _run_cohort_c(args, arms, eval_modes) -> int:
    runs_root = _resolve_runs_root("C", args.runs_root)
    oracle_dir = Path(args.oracle) if args.oracle else DEFAULT_ORACLE_DIR_C
    oracle = _load_cohort_c_oracle_map(oracle_dir)

    explicit = _load_explicit_capsules(args.capsules) if args.capsules else None
    capsules = resolve_capsules_c(
        runs_root, arms, explicit, oracle,
        policy=getattr(args, "abstain_policy", "union"),
    )

    per_arm = {arm: score_arm_c(runs_root, arm, capsules, oracle) for arm in arms}
    _attach_metrics(per_arm)
    report = {
        "cohort": "C", "ts": _now_iso(),
        "runs_root": str(runs_root), "oracle": str(oracle_dir),
        "arms": arms, "eval_modes": eval_modes,
        "abstain_policy": getattr(args, "abstain_policy", "union"),
        "capsules": capsules, "per_arm": per_arm,
    }
    print(render_console_report("C", eval_modes, arms, capsules, per_arm))
    _print_headline(per_arm)
    _maybe_write_out(args.out, report)
    return 0


def run(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    cohort = args.cohort.upper()
    arms = list(args.arms)
    eval_modes = _resolve_eval_modes(cohort, args.eval_modes)

    if cohort == "A":
        return _run_cohort_a(args, arms, eval_modes)
    if cohort == "C":
        return _run_cohort_c(args, arms, eval_modes)
    return _run_cohort_b(args, arms, eval_modes)


if __name__ == "__main__":
    raise SystemExit(run())
