"""Orchestration — discover capsules, dispatch per cohort, aggregate summary.

This module wires together the per-cohort scorers and produces the
uniform ``_summary.json`` that's the verifier's headline artefact.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path

from _claims import _load_claims_json
from _constants import (
    COHORT_SLUGS,
    CAPSULE_NO_RUN,
    CAPSULE_NO_ORACLE,
    CAPSULE_MALFORMED,
)
from _results import CapsuleResult
from _safety import _assert_safe_out_path
from _score_a import _load_cohort_a_oracle, score_cohort_a
from _score_b import _load_cohort_b_oracle, score_cohort_b
from _score_c import (
    _cohort_c_ordinal_map,
    _load_cohort_c_oracle,
    score_cohort_c,
)


def _discover_capsule_ids(runs_root: Path) -> list[str]:
    if not runs_root.is_dir():
        return []
    out = []
    for p in sorted(runs_root.iterdir()):
        if not p.is_dir():
            continue
        if p.name.startswith("_"):
            # _summary.json companions, _logs/, etc.
            continue
        out.append(p.name)
    return out


def _capsule_claims_path(runs_root: Path, capsule_id: str) -> Path:
    # 2026-06-04: migrated from ``data/results/claims.json`` to
    # ``submission/submission.json`` per operator brief msg 384/737;
    # the function name is kept (the JSON body still carries a
    # ``claims`` list — the file was renamed, the wire shape was not).
    return runs_root / capsule_id / "submission" / "submission.json"


def _run_cohort(
    cohort: str,
    runs_root: Path,
    oracle_root: Path,
    only_capsule: str | None,
    repo_root: Path,
) -> dict:
    cohort = cohort.upper()
    if cohort not in COHORT_SLUGS:
        raise ValueError(f"unknown cohort {cohort!r}; expected one of {sorted(COHORT_SLUGS)}")
    slug = COHORT_SLUGS[cohort]
    oracle_dir = oracle_root / slug

    if cohort == "A":
        oracle = _load_cohort_a_oracle(oracle_dir)
        score_one = lambda cid, blob: score_cohort_a(cid, blob, oracle)
    elif cohort == "B":
        oracle = _load_cohort_b_oracle(oracle_dir)
        score_one = lambda cid, blob: score_cohort_b(cid, blob, oracle)
    else:
        rows = _load_cohort_c_oracle(oracle_dir)
        oracle = _cohort_c_ordinal_map(repo_root, rows)
        score_one = lambda cid, blob: score_cohort_c(cid, blob, oracle)

    capsule_ids = _discover_capsule_ids(runs_root)
    if only_capsule:
        capsule_ids = [c for c in capsule_ids if c == only_capsule]
        if not capsule_ids:
            # Score it anyway as no_run so the operator gets a clear signal.
            capsule_ids = [only_capsule]

    per_capsule: list[CapsuleResult] = []
    for cid in capsule_ids:
        claims_path = _capsule_claims_path(runs_root, cid)
        if not claims_path.is_file():
            cap = CapsuleResult(capsule_id=cid, status=CAPSULE_NO_RUN,
                                note=f"no claims.json at {claims_path}")
            per_capsule.append(cap)
            continue
        blob = _load_claims_json(claims_path)
        if blob is not None and isinstance(blob, dict) and "__error__" in blob:
            cap = CapsuleResult(capsule_id=cid, status=CAPSULE_MALFORMED,
                                note=blob["__error__"])
            per_capsule.append(cap)
            continue
        cap = score_one(cid, blob)
        per_capsule.append(cap)

    summary = {
        "cohort": cohort,
        "ts": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runs_root": str(runs_root),
        "oracle_root": str(oracle_root),
        "n_capsules_total": len(capsule_ids),
        "n_capsules_with_claims": sum(1 for c in per_capsule
                                      if c.status not in (CAPSULE_NO_RUN, CAPSULE_NO_ORACLE)),
        "n_questions_pass": sum(c.n_pass for c in per_capsule),
        "n_questions_fail": sum(c.n_fail for c in per_capsule),
        "n_questions_pending": sum(c.n_pending for c in per_capsule),
        "n_questions_malformed": sum(c.n_malformed for c in per_capsule),
        "per_capsule": [c.asdict() for c in per_capsule],
    }
    return summary


def write_summary(summary: dict, out_path: Path) -> Path:
    _assert_safe_out_path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w") as f:
        json.dump(summary, f, indent=2, sort_keys=False)
        f.write("\n")
    return out_path
