"""Cohort C (BioMysteryBench preview) arm scoring — delegates to ``_score_c``.

All preview problems use ``answer_rubric`` (free-text grading criterion)
→ currently PENDING. The follow-up LLM-scorer PR will backfill these
records; the per-question record carries everything the scorer needs.

Per-cohort knobs:
- Capsule id format is ``problem-NN`` (e.g. ``problem-01``). Mirrors the
  leading-zero trap from ``bix-NN``; the canonical form strips zeros
  (``problem-01`` -> ``problem-1``).
- Eval family is ``rubric``; the cohort-C scoring will mostly emit
  PENDING per question until the LLM-scorer follow-up PR lands. That's
  expected; the report just needs to surface ``n_pending`` cleanly.
"""

from __future__ import annotations

import re
from pathlib import Path

from ._common import (
    CLAIMS_RELATIVE_PATH,
    REPO_ROOT,
    load_claims_blob,
    load_shared_verify_module,
    natural_sort_key,
)


PROBLEM_ID_RE = re.compile(r"^(problem)-0*(\d+)$", re.IGNORECASE)


def normalize_problem_id(s: str) -> str:
    """Strip leading zeros from a problem-NN id (cohort C).

    problem-01 -> problem-1; problem-1 -> problem-1; problem-10 -> problem-10.
    Analogous to ``normalize_bix_id``.
    """
    if not isinstance(s, str):
        return s
    m = PROBLEM_ID_RE.match(s.strip())
    if not m:
        return s.strip()
    return f"{m.group(1).lower()}-{int(m.group(2))}"


def discover_capsules_for_arm_c(runs_root: Path, arm: str) -> set[str]:
    """Return set of canonical problem-ids with claims.json under arm."""
    arm_dir = runs_root / arm
    out: set[str] = set()
    if not arm_dir.is_dir():
        return out
    for child in sorted(arm_dir.iterdir()):
        if not child.is_dir() or not PROBLEM_ID_RE.match(child.name):
            continue
        if (child / CLAIMS_RELATIVE_PATH).is_file():
            out.add(normalize_problem_id(child.name))
    return out


def arm_claims_path_c(runs_root: Path, arm: str, canonical_pid: str) -> Path | None:
    """Resolve cohort-C claims.json, trying padded + unpadded problem-NN names."""
    arm_dir = runs_root / arm
    if not arm_dir.is_dir():
        return None
    m = PROBLEM_ID_RE.match(canonical_pid)
    if not m:
        return None
    num = int(m.group(2))
    for name in (f"problem-{num}", f"problem-{num:02d}", f"problem-{num:03d}"):
        p = arm_dir / name / CLAIMS_RELATIVE_PATH
        if p.is_file():
            return p
    return None


def load_cohort_c_oracle_map(oracle_dir: Path) -> dict[str, dict]:
    """Load the cohort-C oracle into a problem-NN -> row mapping.

    Delegates to ``_score_c._load_cohort_c_oracle`` + ``_cohort_c_ordinal_map``;
    the ordinal map also adds upstream-id keys so callers that pass
    those directly resolve too.
    """
    score_c_mod = load_shared_verify_module("_score_c")
    rows = score_c_mod._load_cohort_c_oracle(oracle_dir)
    return score_c_mod._cohort_c_ordinal_map(REPO_ROOT, rows)


def resolve_capsules_c(
    runs_root: Path,
    arms: list[str],
    explicit: list[str] | None,
    oracle_by_id: dict[str, dict],
    policy: str = "intersection",
) -> list[str]:
    """Resolve cohort-C capsule set: explicit list or auto-discover.

    ``policy`` (only consulted when ``explicit`` is None):
    - ``"intersection"``: capsules present in EVERY arm (legacy default).
    - ``"union"``: capsules present in AT LEAST ONE arm. Needed for the
      headline P/R/F1 table so the missing-arm contribution is counted
      as abstain rather than dropped.
    """
    if explicit:
        return sorted({normalize_problem_id(c) for c in explicit},
                      key=natural_sort_key)
    per_arm = [discover_capsules_for_arm_c(runs_root, arm) for arm in arms]
    if not per_arm:
        chosen: set[str] = set()
    elif policy == "union":
        chosen = set().union(*per_arm)
    else:
        chosen = set(per_arm[0])
        for s in per_arm[1:]:
            chosen &= s
    # Restrict to ordinal-keyed oracle entries (problem-NN form) so the
    # capsule list mirrors what's actually on disk per arm.
    ordinal_canon = {
        normalize_problem_id(k) for k in oracle_by_id if PROBLEM_ID_RE.match(k)
    }
    return sorted(chosen & ordinal_canon, key=natural_sort_key)


def _capsule_result_to_arm_entry(cap_result) -> dict:
    """Convert a CapsuleResult from score_cohort_c to the per-arm report shape."""
    cap_pass = cap_fail = cap_pending = 0
    per_q: list[dict] = []
    for q in cap_result.per_question:
        passed = q.status == "PASS"
        if passed:
            cap_pass += 1
        elif q.status == "PENDING":
            cap_pending += 1
        else:
            cap_fail += 1
        per_q.append({
            "question_id": q.question,
            "expected": q.expected,
            "got": q.got,
            "passed": bool(passed),
            "status": q.status,
            "eval_mode": "rubric",
            "note": q.note,
        })
    n_cap = cap_pass + cap_fail + cap_pending
    return {
        "capsule": cap_result.capsule_id,
        "n_questions": n_cap,
        "n_pass": cap_pass,
        "n_fail": cap_fail,
        "n_pending": cap_pending,
        "accuracy": (cap_pass / n_cap) if n_cap else None,
        "per_question": per_q,
        "note": cap_result.note,
    }


def _oracle_lookup_key(canonical_pid: str, oracle_by_id: dict[str, dict]) -> str:
    """Map canonical ``problem-N`` -> the key actually present in the oracle map.

    The upstream ``_cohort_c_ordinal_map`` produces zero-padded keys
    (``problem-01`` etc), so to delegate to ``score_cohort_c`` we look up
    the matching padded form. Returns ``canonical_pid`` unchanged when no
    padded variant is found (so score_cohort_c reports it as no_oracle).
    """
    m = PROBLEM_ID_RE.match(canonical_pid)
    if not m:
        return canonical_pid
    num = int(m.group(2))
    for name in (canonical_pid, f"problem-{num:02d}", f"problem-{num:03d}"):
        if name in oracle_by_id:
            return name
    return canonical_pid


def score_arm_c(
    runs_root: Path,
    arm: str,
    capsules: list[str],
    oracle_by_id: dict[str, dict],
) -> dict:
    """Score one arm for cohort C by delegating to score_cohort_c."""
    score_c_mod = load_shared_verify_module("_score_c")
    score_cohort_c = score_c_mod.score_cohort_c

    per_capsule: list[dict] = []
    n_pass = n_fail = n_pending = n_questions = 0

    for cid in capsules:
        claims_p = arm_claims_path_c(runs_root, arm, cid)
        if claims_p is None:
            # Synthesize a per-question MALFORMED record so the 3-way
            # metrics module classifies the missing-run as ABSTAIN
            # rather than WRONG. Legacy n_fail is left at 1 for
            # back-compat with the old correct/total accuracy.
            per_capsule.append({
                "capsule": cid, "n_questions": 1,
                "n_pass": 0, "n_fail": 1, "n_pending": 0,
                "accuracy": 0.0,
                "per_question": [{
                    "question_id": cid,
                    "expected": None,
                    "got": None,
                    "passed": False,
                    "status": "MALFORMED",
                    "eval_mode": "rubric",
                    "note": "claims.json missing",
                }],
                "note": "claims.json missing",
            })
            n_questions += 1
            n_fail += 1
            continue
        blob = load_claims_blob(claims_p)
        # Pass the oracle-shaped key (zero-padded) so score_cohort_c's
        # lookup hits; then re-canonicalise the capsule_id for the report
        # so the column stays bix-id-shaped (no padding surprise for the
        # operator).
        lookup_key = _oracle_lookup_key(cid, oracle_by_id)
        cap_result = score_cohort_c(lookup_key, blob, oracle_by_id)
        cap_result.capsule_id = cid
        entry = _capsule_result_to_arm_entry(cap_result)
        per_capsule.append(entry)
        n_pass += entry["n_pass"]
        n_fail += entry["n_fail"]
        n_pending += entry["n_pending"]
        n_questions += entry["n_questions"]

    accuracy = (n_pass / n_questions) if n_questions else 0.0
    return {
        "n_questions": n_questions, "n_pass": n_pass, "n_fail": n_fail,
        "n_pending": n_pending,
        "accuracy": round(accuracy, 6), "per_capsule": per_capsule,
    }
