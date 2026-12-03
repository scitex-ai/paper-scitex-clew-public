"""Cohort B (BixBench) arm scoring.

This is the standalone, inlined ``str_verifier`` path. It mirrors
``scripts/cohorts/_shared/verify/_score_b.py::_score_b_str`` (and
``_shared/verify/_numeric.py``); parity is asserted by
``tests/scripts/test_calc_score.py::TestParity``.

The B path is kept inlined (not delegated to the shared verifier) so
that the operator's top-level scorer remains a single-file fast path
for the most common cohort.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Iterable

from ._common import (
    CLAIMS_RELATIVE_PATH,
    extract_claims_list,
    load_claims_blob,
    natural_sort_key,
)


# ---------------------------------------------------------------------------
# str_verifier (mirrors _shared/verify/_score_b.py)
# ---------------------------------------------------------------------------

_NUM_NORMALIZE_RE = re.compile(r"[, _]")


def to_float(x: Any) -> float | None:
    """Numeric coercion mirroring CORE-Bench evaluations.py (strip '%')."""
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)) and not (isinstance(x, float) and math.isnan(x)):
        return float(x)
    if isinstance(x, str):
        s = x.strip().replace("%", "")
        try:
            return float(s)
        except ValueError:
            return None
    return None


def normalize_numeric_string(s: str) -> str:
    """Strip thousands-separators / spaces / underscores from a numeric string."""
    return _NUM_NORMALIZE_RE.sub("", s.strip())


def score_b_str(expected: Any, reported: Any) -> bool:
    """Case-insensitive equality after strip, with numeric-string fallback."""
    if expected is None:
        return False
    ex_norm = str(expected).strip().lower()
    rep_norm = str(reported).strip().lower()
    if ex_norm == rep_norm:
        return True
    ex_num = to_float(normalize_numeric_string(str(expected)))
    rep_num = to_float(normalize_numeric_string(str(reported)))
    if ex_num is not None and rep_num is not None:
        return math.isclose(ex_num, rep_num, rel_tol=1e-9, abs_tol=1e-9)
    return False


# ---------------------------------------------------------------------------
# bix-id handling
# ---------------------------------------------------------------------------

BIX_ID_RE = re.compile(r"^(bix)-0*(\d+)$", re.IGNORECASE)


def normalize_bix_id(s: str) -> str:
    """Strip a single leading zero from the numeric part of a bix-id.

    bix-01 -> bix-1; bix-1 -> bix-1; bix-10 -> bix-10; bix-09 -> bix-9.
    """
    if not isinstance(s, str):
        return s
    m = BIX_ID_RE.match(s.strip())
    if not m:
        return s.strip()
    return f"{m.group(1).lower()}-{int(m.group(2))}"


def find_claim_answer(claims: list[dict], question_id: str) -> Any:
    """Return the agent's answer for ``question_id``, or ``None`` if missing.

    Mirrors the lookup pattern in
    ``_shared/verify/_claims.py::_find_answer_for_key`` but narrower:
    matches case-insensitively on common id-aliases.
    """
    if not isinstance(claims, list) or not question_id:
        return None
    norm = question_id.strip().lower()
    for c in claims:
        if not isinstance(c, dict):
            continue
        for alias in ("question_id", "id", "key", "question"):
            v = c.get(alias)
            if isinstance(v, str) and v.strip().lower() == norm:
                return c.get("answer", c.get("value", c.get("result")))
    return None


# ---------------------------------------------------------------------------
# Oracle + discovery
# ---------------------------------------------------------------------------


def load_oracle(oracle_path: Path) -> list[dict]:
    """Load BixBench.jsonl into a list of records."""
    out: list[dict] = []
    if not oracle_path.is_file():
        raise FileNotFoundError(f"oracle file not found: {oracle_path}")
    with oracle_path.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def oracle_questions_by_short_id(
    oracle: list[dict],
    eval_modes: Iterable[str],
) -> dict[str, list[dict]]:
    """Group oracle records by canonical short_id, filtered to eval_modes."""
    modes = set(eval_modes)
    out: dict[str, list[dict]] = {}
    for rec in oracle:
        if rec.get("eval_mode") not in modes:
            continue
        sid = normalize_bix_id(rec.get("short_id") or "")
        if not sid:
            continue
        out.setdefault(sid, []).append(rec)
    return out


def discover_capsules_for_arm(runs_root: Path, arm: str) -> set[str]:
    """Return set of canonical short_ids with a claims.json under arm."""
    arm_dir = runs_root / arm
    out: set[str] = set()
    if not arm_dir.is_dir():
        return out
    for child in sorted(arm_dir.iterdir()):
        if not child.is_dir() or not BIX_ID_RE.match(child.name):
            continue
        if (child / CLAIMS_RELATIVE_PATH).is_file():
            out.add(normalize_bix_id(child.name))
    return out


def arm_claims_path(runs_root: Path, arm: str, canonical_sid: str) -> Path | None:
    """Resolve claims.json for arm/capsule, trying padded + unpadded names."""
    arm_dir = runs_root / arm
    if not arm_dir.is_dir():
        return None
    m = BIX_ID_RE.match(canonical_sid)
    if not m:
        return None
    num = int(m.group(2))
    for name in (f"bix-{num}", f"bix-{num:02d}", f"bix-{num:03d}"):
        p = arm_dir / name / CLAIMS_RELATIVE_PATH
        if p.is_file():
            return p
    return None


# ---------------------------------------------------------------------------
# Per-arm scoring + capsule resolution
# ---------------------------------------------------------------------------


def resolve_capsules(
    runs_root: Path,
    arms: list[str],
    explicit: list[str] | None,
    oracle_by_sid: dict[str, list[dict]],
    policy: str = "intersection",
) -> list[str]:
    """Resolve the capsule set: explicit list or auto-discover.

    ``policy`` (only consulted when ``explicit`` is None):
    - ``"intersection"``: capsules present in EVERY arm (legacy default).
    - ``"union"``: capsules present in AT LEAST ONE arm. Needed for the
      headline P/R/F1 table — a capsule scitex solved but plain didn't
      should still appear, with plain's contribution counted as abstains.
    """
    if explicit:
        return sorted({normalize_bix_id(c) for c in explicit}, key=natural_sort_key)
    per_arm = [discover_capsules_for_arm(runs_root, arm) for arm in arms]
    if not per_arm:
        chosen: set[str] = set()
    elif policy == "union":
        chosen = set().union(*per_arm)
    else:
        chosen = set(per_arm[0])
        for s in per_arm[1:]:
            chosen &= s
    return sorted(chosen & set(oracle_by_sid.keys()), key=natural_sort_key)


def score_arm(
    runs_root: Path,
    arm: str,
    capsules: list[str],
    oracle_by_sid: dict[str, list[dict]],
) -> dict:
    """Score one arm; returns the per-arm dict for the report."""
    per_capsule: list[dict] = []
    n_pass = n_fail = n_questions = 0

    for sid in capsules:
        questions = oracle_by_sid.get(sid, [])
        if not questions:
            per_capsule.append({
                "capsule": sid, "n_questions": 0, "n_pass": 0, "n_fail": 0,
                "n_pending": 0,
                "accuracy": None, "per_question": [],
                "note": "no oracle questions in selected eval_modes",
            })
            continue

        claims_p = arm_claims_path(runs_root, arm, sid)
        if claims_p is None:
            per_capsule.append({
                "capsule": sid, "n_questions": len(questions),
                "n_pass": 0, "n_fail": len(questions), "n_pending": 0,
                "accuracy": 0.0,
                "per_question": [
                    {"question_id": q.get("question_id"),
                     "expected": q.get("ideal"), "got": None,
                     "passed": False, "note": "claims.json missing"}
                    for q in questions
                ],
                "note": "claims.json missing",
            })
            n_questions += len(questions)
            n_fail += len(questions)
            continue

        blob = load_claims_blob(claims_p)
        claims = extract_claims_list(blob)

        cap_pass = cap_fail = 0
        per_q: list[dict] = []
        for q in questions:
            qid = q.get("question_id")
            ideal = q.get("ideal")
            ans = find_claim_answer(claims, qid) if qid else None
            # Fallback: some agents emit a `question` field that carries
            # the full oracle question text rather than the canonical
            # `bix-N-qK` id. Mirrors _shared/verify/_score_b.py's two-pass
            # lookup (qid first, then question text). Without this, capsules
            # whose claims.json uses the text-as-key shape were silently
            # under-counted as 0/N rather than matched to their answers.
            if ans is None:
                qtext = q.get("question")
                if isinstance(qtext, str) and qtext.strip():
                    ans = find_claim_answer(claims, qtext)
            ok = score_b_str(ideal, ans) if ans is not None else False
            if ok:
                cap_pass += 1
            else:
                cap_fail += 1
            per_q.append({
                "question_id": qid, "expected": ideal,
                "got": ans, "passed": bool(ok),
            })

        n_cap = cap_pass + cap_fail
        n_pass += cap_pass
        n_fail += cap_fail
        n_questions += n_cap
        per_capsule.append({
            "capsule": sid, "n_questions": n_cap,
            "n_pass": cap_pass, "n_fail": cap_fail, "n_pending": 0,
            "accuracy": (cap_pass / n_cap) if n_cap else None,
            "per_question": per_q,
        })

    accuracy = (n_pass / n_questions) if n_questions else 0.0
    return {
        "n_questions": n_questions, "n_pass": n_pass, "n_fail": n_fail,
        "n_pending": 0,
        "accuracy": round(accuracy, 6), "per_capsule": per_capsule,
    }
