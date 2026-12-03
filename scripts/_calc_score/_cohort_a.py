"""Cohort A (CORE-Bench) arm scoring — delegates to ``_score_a.score_cohort_a``.

Unlike cohort B (which keeps its scorer inlined for standalone-ness),
cohort A delegates to the shared verifier so the numeric 95 % PI logic
(Student's-t table + stdlib fallback) lives in exactly one place. We
just convert each ``CapsuleResult`` into the per-arm report shape the
console renderer and JSON writer expect.

Per-cohort knobs:
- Capsule id format is upstream-shaped ``capsule-<digits>`` (e.g.
  ``capsule-7038571``); no leading-zero trap.
- Eval families: ``numeric`` / ``string_equality`` / ``set_equality``,
  inferred per-question from the oracle value type (mirrors the
  dispatch in ``_score_a.score_cohort_a``).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

from ._common import (
    CLAIMS_RELATIVE_PATH,
    REPO_ROOT,
    extract_claims_list,
    load_claims_blob,
    load_shared_verify_module,
    natural_sort_key,
)


CAPSULE_ID_RE = re.compile(r"^capsule-\d+$", re.IGNORECASE)

# Keys under which a submission entry may carry the CORE-Bench task id
# (modern for_solver layout writes ``task_id``; older shapes reused the
# generic claim keys).
_TASK_ID_KEYS = ("task_id", "question_id", "id", "question", "key")


# ---------------------------------------------------------------------------
# Modern for_solver layout: run dir name (capsule-001) -> real CORE-Bench id
# ---------------------------------------------------------------------------
# The 2026 for_solver layout renames capsule dirs to a per-arm running
# index (capsule-001, capsule-002, ...) that has NO relation to the real
# CORE-Bench id the oracle (corebench/eval/answers.jsonl, core_train.json)
# is keyed by (capsule-0201225). Three sources recover the real id, tried
# in order:
#   1. PRIMARY: the submission's own first ``task_id``
#      (``corebench/<native>__diff__qN`` -> ``<native>``). This native id
#      was frozen into the submission at run time and is re-stage-proof.
#   2. FALLBACK: the for_solver ``index.jsonl`` (``dir`` -> ``native_id``),
#      used only when there is no submission to parse (e.g. a timed-out
#      capsule with nothing to score). NB: ``index.jsonl``'s friendly
#      ``dir`` (capsule-NNN) is POSITIONAL — assigned by sorting native
#      ids in the *current* manifest — so a re-stage can remap capsule-001
#      to a different native. Only ``native_id`` is stable, and reading
#      the current index for a dir created under an older manifest can
#      mis-map. Harm is bounded: a no-submission capsule scores as all-
#      abstain regardless, so a mis-map only shifts which oracle questions
#      are counted as abstains. Never cache this friendly->native map.
#   3. LAST: the dir name itself (legacy layout where dir == real id, or a
#      malformed submission) so the capsule still appears as an
#      all-abstain row rather than being silently dropped.


def _parse_real_id_from_task_id(task_id: Any) -> str | None:
    """Parse the real capsule id out of a CORE-Bench task id.

    ``corebench/capsule-0201225__hard__q0`` -> ``capsule-0201225``. Drops
    an optional ``<benchmark>/`` prefix, then takes everything before the
    first ``__``. Returns None unless the head looks like a capsule id.
    """
    if not isinstance(task_id, str):
        return None
    tid = task_id.strip()
    if not tid:
        return None
    if "/" in tid:
        tid = tid.split("/", 1)[1]
    head = tid.split("__", 1)[0].strip()
    if head.lower().startswith("capsule-"):
        return head
    return None


def real_capsule_id_from_submission(submission_path: Path) -> str | None:
    """Resolve a run dir's real capsule id from its submission task_ids.

    Loads the submission (JSON array of ``{task_id, answer}`` or a
    ``{claims: [...]}`` wrapper), scans for the first entry carrying a
    ``corebench/<real>__<diff>__q<N>`` task id, and returns ``<real>``.
    Returns None if the submission is missing, empty, or malformed.
    """
    blob = load_claims_blob(submission_path)
    if blob is None:
        return None
    for item in extract_claims_list(blob):
        for key in _TASK_ID_KEYS:
            rid = _parse_real_id_from_task_id(item.get(key))
            if rid:
                return rid
    return None


def _capsule_index_candidates(oracle_dir: Path,
                              override: str | Path | None) -> list[Path]:
    """Candidate locations for the for_solver ``index.jsonl`` map."""
    if override:
        return [Path(override)]
    cands = [
        oracle_dir / "for_solver" / "index.jsonl",
        oracle_dir.parent / "for_solver" / "index.jsonl",
        oracle_dir.parent / "corebench" / "for_solver" / "index.jsonl",
        REPO_ROOT / ".scitex" / "dataset" / "ai-for-science" / "corebench"
        / "for_solver" / "index.jsonl",
    ]
    # De-dup while preserving order.
    seen: set[Path] = set()
    out: list[Path] = []
    for p in cands:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def load_capsule_index(oracle_dir: Path,
                       override: str | Path | None = None) -> dict[str, str]:
    """Load the for_solver ``index.jsonl`` into ``{dir -> native_id}``.

    Each line is a JSON object like
    ``{"dir": "capsule-001", "native_id": "capsule-0201225", ...}``. The
    first readable candidate wins; a missing/unreadable index yields ``{}``
    (callers fall back to the submission-parse resolution).
    """
    for path in _capsule_index_candidates(oracle_dir, override):
        if not path.is_file():
            continue
        out: dict[str, str] = {}
        try:
            with path.open() as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    rec = json.loads(line)
                    if not isinstance(rec, dict):
                        continue
                    d = rec.get("dir") or rec.get("friendly_id")
                    native = rec.get("native_id")
                    if isinstance(d, str) and isinstance(native, str):
                        out[d] = native
        except (OSError, json.JSONDecodeError):
            continue
        if out:
            return out
    return {}


def _real_id_for_dir(runs_root: Path, arm: str, dir_name: str,
                     capsule_index: dict[str, str] | None) -> str:
    """Resolve a single run dir's real capsule id (submission -> index -> dir).

    Submission task_id is PRIMARY: it froze the native id at run time and
    is immune to index.jsonl's positional (re-stageable) capsule-NNN slots.
    index.jsonl is consulted only when no submission is parseable.
    """
    sub = runs_root / arm / dir_name / CLAIMS_RELATIVE_PATH
    rid = real_capsule_id_from_submission(sub)
    if rid:
        return normalize_capsule_a_id(rid)
    if capsule_index and dir_name in capsule_index:
        return normalize_capsule_a_id(capsule_index[dir_name])
    return normalize_capsule_a_id(dir_name)


def arm_dir_to_real_map(runs_root: Path, arm: str,
                        capsule_index: dict[str, str] | None) -> dict[str, str]:
    """Map each discovered run-dir name to its real capsule id for one arm.

    Only dirs carrying a submission are included (mirrors the pre-existing
    discovery contract: a capsule with no submission is not "present" in
    that arm and is instead scored as an all-abstain row via the missing
    branch when the other arm supplies it).
    """
    arm_dir = runs_root / arm
    out: dict[str, str] = {}
    if not arm_dir.is_dir():
        return out
    for child in sorted(arm_dir.iterdir()):
        if not child.is_dir() or not CAPSULE_ID_RE.match(child.name):
            continue
        if not (child / CLAIMS_RELATIVE_PATH).is_file():
            continue
        out[child.name] = _real_id_for_dir(
            runs_root, arm, child.name, capsule_index)
    return out


def normalize_capsule_a_id(s: str) -> str:
    """Cohort-A capsule ids are upstream-shaped (capsule-<digits>); identity.

    On-disk dirs match exactly; there is no leading-zero trap to undo
    (CORE-Bench upstream uses fixed-width ids like ``capsule-7038571``).
    """
    if not isinstance(s, str):
        return s
    return s.strip().lower() if CAPSULE_ID_RE.match(s.strip()) else s.strip()


def discover_capsules_for_arm_a(
    runs_root: Path,
    arm: str,
    capsule_index: dict[str, str] | None = None,
) -> set[str]:
    """Return set of REAL capsule-ids with a submission under arm.

    Each on-disk run dir (modern for_solver names them ``capsule-001``)
    is resolved to its real CORE-Bench id via ``arm_dir_to_real_map``, so
    the returned set joins cleanly to the oracle (keyed by real id) and to
    the sibling arm (whose per-arm dir numbering may differ). Legacy
    layout is an identity no-op (dir name == real id).
    """
    return set(arm_dir_to_real_map(runs_root, arm, capsule_index).values())


def arm_claims_path_a(runs_root: Path, arm: str, capsule_id: str) -> Path | None:
    """Resolve cohort-A claims.json (no padding trap — identity dir name)."""
    arm_dir = runs_root / arm
    if not arm_dir.is_dir():
        return None
    p = arm_dir / capsule_id / CLAIMS_RELATIVE_PATH
    return p if p.is_file() else None


def resolve_capsules_a(
    runs_root: Path,
    arms: list[str],
    explicit: list[str] | None,
    oracle: dict[str, dict],
    policy: str = "intersection",
    capsule_index: dict[str, str] | None = None,
) -> list[str]:
    """Resolve cohort-A capsule set (REAL ids): explicit list or auto-discover.

    Auto-discovery resolves each run dir to its real CORE-Bench id (via
    ``capsule_index`` / submission task_id) so the returned ids join to the
    oracle keyed by real id — the modern for_solver ``capsule-001`` dir
    name never appears here.

    ``policy`` (only consulted when ``explicit`` is None):
    - ``"intersection"``: capsules present in EVERY arm (legacy default).
    - ``"union"``: capsules present in AT LEAST ONE arm. Required for
      headline P/R/F1 fairness — a capsule that scitex solved but plain
      didn't (or vice versa) must still appear in the report, with the
      missing arm's contribution counted as abstains.
    """
    if explicit:
        return sorted({normalize_capsule_a_id(c) for c in explicit},
                      key=natural_sort_key)
    per_arm = [discover_capsules_for_arm_a(runs_root, arm, capsule_index)
               for arm in arms]
    if not per_arm:
        chosen: set[str] = set()
    elif policy == "union":
        chosen = set().union(*per_arm)
    else:
        chosen = set(per_arm[0])
        for s in per_arm[1:]:
            chosen &= s
    return sorted(chosen & set(oracle.keys()), key=natural_sort_key)


def _eval_family_a(value: Any) -> str:
    """Classify an oracle value into one of the cohort-A eval families."""
    if isinstance(value, list):
        return "set_equality"
    if isinstance(value, bool):
        return "string_equality"
    if isinstance(value, (int, float)):
        return "numeric"
    return "string_equality"


def _first_oracle_value_for(record: dict, qkey: str) -> Any:
    for r in (record.get("results") or []):
        if isinstance(r, dict) and qkey in r:
            return r[qkey]
    return None


def _capsule_result_to_arm_entry(cap_result, eval_modes: set[str]) -> dict:
    """Convert a CapsuleResult from score_cohort_a to the per-arm report shape.

    Filters per-question records to ``eval_modes`` and tallies pass/fail/
    pending/malformed at the capsule level.
    """
    cap_pass = cap_fail = cap_pending = 0
    per_q: list[dict] = []
    for q in cap_result.per_question:
        family = _eval_family_a(q.expected)
        if family not in eval_modes:
            continue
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
            "eval_mode": family,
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


def score_arm_a(
    runs_root: Path,
    arm: str,
    capsules: list[str],
    oracle: dict[str, dict],
    eval_modes: Iterable[str],
    capsule_index: dict[str, str] | None = None,
) -> dict:
    """Score one arm for cohort A by delegating to score_cohort_a.

    ``capsules`` are REAL CORE-Bench ids (see ``resolve_capsules_a``). The
    on-disk run dir may be named differently (modern for_solver
    ``capsule-001``), so we build a per-arm real->dir map to locate the
    submission while every oracle lookup / scoring call uses the real id.
    A real id absent from this arm falls through to the missing-run branch
    (all-abstain) exactly as before.
    """
    score_a_mod = load_shared_verify_module("_score_a")
    score_cohort_a = score_a_mod.score_cohort_a
    modes = set(eval_modes)

    # real id -> on-disk dir name for this arm (identity in legacy layout).
    real_to_dir = {
        real: dname
        for dname, real in arm_dir_to_real_map(
            runs_root, arm, capsule_index).items()
    }

    per_capsule: list[dict] = []
    n_pass = n_fail = n_pending = n_questions = 0

    for cid in capsules:
        dir_name = real_to_dir.get(cid, cid)
        claims_p = arm_claims_path_a(runs_root, arm, dir_name)
        if claims_p is None:
            # Synthesize a missing-run entry so the report row still
            # shows up; we count the in-mode questions from the oracle.
            # Per-question records get status=MALFORMED + got=None so
            # the 3-way metrics module classifies them as ABSTAIN (not
            # WRONG). The legacy n_fail tally is preserved for
            # backwards-compat with the old correct/total accuracy.
            record = oracle.get(cid) or {}
            qkeys = set()
            for r in (record.get("results") or []):
                if isinstance(r, dict):
                    qkeys.update(r.keys())
            qkeys_in_mode = [
                k for k in qkeys
                if _eval_family_a(_first_oracle_value_for(record, k)) in modes
            ]
            nq = len(qkeys_in_mode)
            per_q_missing = [
                {
                    "question_id": k,
                    "expected": _first_oracle_value_for(record, k),
                    "got": None,
                    "passed": False,
                    "status": "MALFORMED",
                    "eval_mode": _eval_family_a(
                        _first_oracle_value_for(record, k)
                    ),
                    "note": "claims.json missing",
                }
                for k in qkeys_in_mode
            ]
            per_capsule.append({
                "capsule": cid, "n_questions": nq,
                "n_pass": 0, "n_fail": nq, "n_pending": 0,
                "accuracy": 0.0 if nq else None,
                "per_question": per_q_missing,
                "note": "claims.json missing",
            })
            n_questions += nq
            n_fail += nq
            continue

        blob = load_claims_blob(claims_p)
        cap_result = score_cohort_a(cid, blob, oracle)
        entry = _capsule_result_to_arm_entry(cap_result, modes)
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
