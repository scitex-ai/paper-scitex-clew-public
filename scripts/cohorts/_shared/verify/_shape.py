"""Shape-only validation of the agent's ``claims.json`` (no oracle access).

Used by the ``--validate-only`` CLI flag. The canonical contract is
documented in ``docs/CLAIMS_CONTRACT.md``; this module checks SHAPE
only, does not consult the oracle, does not score correctness, and does
not care whether the agent's answers are right. Meant for the fast
iteration loop:

    smoke -> claims.json -> validate-only -> shape-fix loop -> oracle scoring
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any

from _constants import (
    COHORT_SLUGS,
    SHAPE_OK,
    SHAPE_MISSING,
    SHAPE_UNREADABLE,
    SHAPE_NOT_OBJECT,
    SHAPE_NO_CLAIMS,
    SHAPE_CLAIMS_NOT_LIST,
    SHAPE_CLAIM_NOT_OBJECT,
    SHAPE_CLAIM_MISSING_FIELD,
    SHAPE_CLAIM_NONSTRING_FIELD,
)
from _runner import _capsule_claims_path, _discover_capsule_ids
from _safety import _assert_safe_out_path


def _validate_claim_entry(entry: Any, idx: int) -> tuple[str, str, list[str]]:
    """Validate a single claim object.

    Honest-grounding contract (PR cohort-A null+reason, 2026-06-06):

    - ``question`` is REQUIRED and MUST be a string.
    - ``answer`` is REQUIRED and MUST be either a string (value-grounded
      claim) or ``null`` (honest-null claim).
    - When ``answer`` is null, ``reason`` SHOULD be a non-empty string
      naming the proximal cause; the validator currently soft-tolerates
      a missing/empty ``reason`` (it surfaces as an ``extra_keys`` /
      score-tier signal, not a shape rejection), so legacy agents that
      omit the field still pass shape. The downstream verifier may
      penalise null-without-reason in its own pass.
    - Optional per-claim keys (``source``, ``reason``, etc.) are
      surfaced in ``extra_keys`` so the operator sees what the agent
      added; they do NOT change shape status.

    Returns (status, detail, extra_keys). status is one of SHAPE_OK or
    one of the per-claim MALFORMED_* values.
    """
    if not isinstance(entry, dict):
        return (SHAPE_CLAIM_NOT_OBJECT,
                f"claims[{idx}] is {type(entry).__name__}, expected object",
                [])
    missing = [k for k in ("question", "answer") if k not in entry]
    if missing:
        return (SHAPE_CLAIM_MISSING_FIELD,
                f"claims[{idx}] missing required field(s): {missing}",
                [])
    # ``question`` is always required to be a string. ``answer`` may be
    # either a string OR ``None`` (honest-null per the cohort-A null+
    # reason contract; see Step 3b in
    # scripts/cohorts/_shared/prompts/CLEW_EVAL_ADAPTER.md).
    q = entry.get("question")
    a = entry.get("answer")
    if not isinstance(q, str):
        return (SHAPE_CLAIM_NONSTRING_FIELD,
                f"claims[{idx}] field(s) not string: "
                f"{{'question': {type(q).__name__}}}",
                [])
    if a is not None and not isinstance(a, str):
        return (SHAPE_CLAIM_NONSTRING_FIELD,
                f"claims[{idx}] field(s) not string-or-null: "
                f"{{'answer': {type(a).__name__}}}",
                [])
    extras = sorted(k for k in entry if k not in ("question", "answer"))
    return (SHAPE_OK, "", extras)


def validate_shape(claims_path: Path) -> dict:
    """Validate one capsule's claims.json against the canonical contract.

    Returns a dict with: status (one of SHAPE_*), detail
    (human-readable diagnostic), n_claims (int, only meaningful when
    shape is OK), extra_keys (sorted unique list of non-canonical
    fields seen across all claims), top_level_keys (keys present on
    the top-level object).
    """
    out = {
        "status": SHAPE_OK,
        "detail": "",
        "n_claims": 0,
        "extra_keys": [],
        "top_level_keys": [],
    }
    if not claims_path.is_file():
        out["status"] = SHAPE_MISSING
        out["detail"] = f"no claims.json at {claims_path}"
        return out

    try:
        with claims_path.open() as f:
            blob = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        out["status"] = SHAPE_UNREADABLE
        out["detail"] = f"failed to read claims.json: {exc}"
        return out

    if not isinstance(blob, dict):
        out["status"] = SHAPE_NOT_OBJECT
        out["detail"] = (
            f"top level is {type(blob).__name__}, expected object "
            f"({{\"capsule_id\": ..., \"claims\": [...]}})"
        )
        return out

    out["top_level_keys"] = sorted(blob.keys())

    if "claims" not in blob:
        out["status"] = SHAPE_NO_CLAIMS
        out["detail"] = (
            f"top-level object has no `claims` key "
            f"(keys present: {out['top_level_keys']})"
        )
        return out

    claims = blob["claims"]
    if not isinstance(claims, list):
        out["status"] = SHAPE_CLAIMS_NOT_LIST
        out["detail"] = (
            f"`claims` is {type(claims).__name__}, expected array"
        )
        return out

    out["n_claims"] = len(claims)
    seen_extras: set[str] = set()
    for i, entry in enumerate(claims):
        status, detail, extras = _validate_claim_entry(entry, i)
        if status != SHAPE_OK:
            out["status"] = status
            out["detail"] = detail
            out["extra_keys"] = sorted(seen_extras | set(extras))
            return out
        seen_extras.update(extras)

    out["extra_keys"] = sorted(seen_extras)
    return out


def run_validate_only(
    cohort: str,
    runs_root: Path,
    only_capsule: str | None,
) -> dict:
    """Shape-only sweep of a cohort's runs root (no oracle access).

    Writes a separate summary at ``<runs-root>/_shape_summary.json``.
    Does not touch ``_summary.json`` and does not consult the oracle.
    Mirrors the per-capsule iterator used by the scoring path.
    """
    cohort = cohort.upper()
    if cohort not in COHORT_SLUGS:
        raise ValueError(f"unknown cohort {cohort!r}; expected one of {sorted(COHORT_SLUGS)}")

    capsule_ids = _discover_capsule_ids(runs_root)
    if only_capsule:
        capsule_ids = [c for c in capsule_ids if c == only_capsule]
        if not capsule_ids:
            capsule_ids = [only_capsule]

    per_capsule = []
    counts: dict[str, int] = {}
    for cid in capsule_ids:
        claims_path = _capsule_claims_path(runs_root, cid)
        rec = validate_shape(claims_path)
        per_capsule.append({"capsule_id": cid, **rec})
        counts[rec["status"]] = counts.get(rec["status"], 0) + 1

    summary = {
        "cohort": cohort,
        "ts": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runs_root": str(runs_root),
        "mode": "validate-only",
        "n_capsules_total": len(capsule_ids),
        "n_ok": counts.get(SHAPE_OK, 0),
        "n_missing": counts.get(SHAPE_MISSING, 0),
        "n_malformed": sum(v for k, v in counts.items()
                           if k not in (SHAPE_OK, SHAPE_MISSING)),
        "status_counts": counts,
        "per_capsule": per_capsule,
    }
    return summary


def write_shape_summary(summary: dict, out_path: Path) -> Path:
    _assert_safe_out_path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w") as f:
        json.dump(summary, f, indent=2, sort_keys=False)
        f.write("\n")
    return out_path
