"""Cohort A (CORE-Bench) scoring.

Mirrors the upstream ``evaluations.py`` (shipped under
``$SCITEX_ORACLES_ROOT/cohort_a_corebench/``) in stdlib + a Student's-t
critical-value table, so the verifier runs in the agent venv with no
scipy/numpy dependency.

Scoring rules:
- numeric: 95 % prediction interval over the 3 reproduced runs.
  ``lo, hi = mean ± t_{0.975, n-1} * sd * sqrt(1 + 1/n)``. When ``n=1``
  (no spread) we fall back to ±5 % relative tolerance and flag it on
  the per-question record.
- string: case-insensitive equality after ``strip()``.
- list:   set equality (string-coerced).

Calibrated abstention (2026-06-08, figure-Q closure work)
---------------------------------------------------------
A claim emitted as ``{"answer": null, "reason": "agent abstained: ..."}``
(or the free-text equivalent
``{"answer": "cannot determine from available evidence", "reason": "..."}``)
maps to ``STATUS_PENDING`` (INCONCLUSIVE), NOT to ``STATUS_MALFORMED``.
This mirrors how oracle-null (no oracle record for a capsule) is
classified: the agent has honestly signalled "no decision available",
so the verifier records it but does not penalise it as a wrong answer.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from _claims import _extract_claims_list, _find_answer_for_key
from _constants import (
    STATUS_PASS,
    STATUS_FAIL,
    STATUS_PENDING,
    STATUS_MALFORMED,
    CAPSULE_NO_ORACLE,
    CAPSULE_PARTIAL,
)
from _numeric import _to_float
from _results import CapsuleResult, QResult


# Canonical free-text answer string for agent-side abstention. Paired
# with a ``reason`` starting with ``"agent abstained"`` (case-
# insensitive). Both are documented in
# ``scripts/cohorts/_shared/prompts/FIGURE_Q_SOURCE_TRACE.md``.
_ABSTAIN_ANSWER_TEXT = "cannot determine from available evidence"
_ABSTAIN_REASON_PREFIX = "agent abstained"


def _find_claim_for_key(
    claims: list[dict],
    key: str,
    key_aliases: tuple[str, ...] = ("question", "question_id", "id", "key",
                                    "task_id"),
) -> dict | None:
    """Return the full claim dict matching ``key``, or ``None``.

    Mirrors the lookup logic in ``_find_answer_for_key`` but returns
    the claim object itself so the cohort-A scorer can inspect the
    ``reason`` field (for calibrated abstention) in addition to the
    bare ``answer``.
    """
    norm_key = (key or "").strip().lower()
    if not norm_key:
        return None
    for c in claims:
        for alias in key_aliases:
            v = c.get(alias)
            if isinstance(v, str) and v.strip().lower() == norm_key:
                return c
    # Loose fallback: substring match (same cutoff as
    # ``_find_answer_for_key``) so calibrated abstention works even
    # when the agent emits a slightly different question phrasing.
    for c in claims:
        q = c.get("question")
        if isinstance(q, str):
            qn = q.strip().lower().rstrip(".?!")
            kn = norm_key.rstrip(".?!")
            if len(kn) >= 8 and len(qn) >= 8:
                head = min(len(kn), len(qn))
                if kn[:head] == qn[:head]:
                    return c
            if kn in qn or qn in kn:
                return c
    return None


def _is_agent_abstention(claim: dict | None) -> bool:
    """Return True iff ``claim`` is the calibrated-abstention pattern.

    Two forms are accepted (documented in
    ``scripts/cohorts/_shared/prompts/FIGURE_Q_SOURCE_TRACE.md``):

    1. ``answer is None`` AND ``reason`` startswith ``"agent abstained"``.
    2. ``answer`` equals (case-insensitive)
       ``"cannot determine from available evidence"`` AND ``reason``
       startswith ``"agent abstained"``.

    The ``reason`` prefix is required to keep the routing intentional:
    a stray ``answer: null`` with no reason still maps to MALFORMED
    (the agent failed to answer at all).
    """
    if not isinstance(claim, dict):
        return False
    reason = claim.get("reason")
    if not (isinstance(reason, str)
            and reason.strip().lower().startswith(_ABSTAIN_REASON_PREFIX)):
        return False
    ans = claim.get("answer")
    if ans is None:
        return True
    if isinstance(ans, str) and ans.strip().lower() == _ABSTAIN_ANSWER_TEXT:
        return True
    return False


# Student's t critical value at p=0.975 (two-tailed 95%) for small n.
# Mirrors scipy.stats.t.ppf(0.975, df). Table covers df=1..30, which is
# more than enough for CORE-Bench (typically 3 reproduced runs per
# capsule). For df beyond 30 we fall back to the asymptotic 1.96.
_T_CRIT_975 = {
    1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571,
    6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228,
    11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131,
    16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093, 20: 2.086,
    21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060,
    26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045, 30: 2.042,
}


def _t_crit_95(df: int) -> float:
    if df <= 0:
        return float("nan")
    return _T_CRIT_975.get(df, 1.960)


def _score_a_numeric(values: list[float], reported: float) -> tuple[bool, str]:
    """95% prediction interval per CORE-Bench evaluations.py.

    Returns (in_range, note).

    Degenerate-PI fallback (operator directive 2026-06-08): when all
    reference values are bit-identical the PI collapses to a single
    point and exact equality is unreasonable — it demands more
    precision than the published number claims. We fall back to the
    sig-fig-aware comparator in ``_sigfig.is_close_sigfig``, which
    derives the tolerance from the reference value's significant
    figures. ``0.99956 ≈ 0.9996`` (4 SF) now PASSES; ``0.59`` vs
    ``0.59375`` (5 SF) still FAILS because the agent's 2-SF report
    is a real precision loss the comparator can't paper over.
    """
    from _sigfig import is_close_sigfig

    n = len(values)
    if n == 0:
        return False, "empty-oracle-values"
    if n == 1:
        # No spread → sig-fig comparator (was ±5% flat tolerance).
        v = values[0]
        ok = is_close_sigfig(reported, v)
        return ok, f"n=1, sig-fig-tol"
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    sd = math.sqrt(var)
    t = _t_crit_95(n - 1)
    half = t * sd * math.sqrt(1 + 1 / n)
    lo, hi = mean - half, mean + half
    # Degenerate-PI: zero-width interval (all reference reruns gave the
    # same float). Sig-fig comparator instead of exact equality.
    if half == 0:
        ok = is_close_sigfig(reported, mean)
        return ok, f"degenerate-PI@{mean:.6g}, sig-fig-tol"
    return lo <= reported <= hi, f"95%-PI=[{lo:.6g},{hi:.6g}]"


def _score_a_string(expected: Any, reported: Any) -> bool:
    return str(reported).strip().lower() == str(expected).strip().lower()


def _score_a_list(expected: list, reported: Any) -> bool:
    if isinstance(reported, list):
        try:
            return set(map(str, reported)) == set(map(str, expected))
        except TypeError:
            return reported == expected
    return False


def _native_from_task_id(task_id: Any) -> str | None:
    """``corebench/capsule-7038571__hard__q0`` -> ``capsule-7038571``.

    Drops an optional ``<benchmark>/`` prefix, then takes everything
    before the first ``__``. Used only as a defensive fallback when an
    answers.jsonl line lacks ``meta.capsule_id``.
    """
    if not isinstance(task_id, str):
        return None
    tid = task_id.strip()
    if "/" in tid:
        tid = tid.split("/", 1)[1]
    head = tid.split("__", 1)[0].strip()
    return head or None


def _load_cohort_a_oracle_jsonl(jsonl_path: Path) -> dict[str, dict]:
    """Load the modern scitex-dataset ``answers.jsonl`` into the internal shape.

    Each line is one question-reference sample (one reference row, not
    necessarily one question):
      ``{"answer": {"value": <v>},
         "meta": {"capsule_id": "capsule-7038571", ...},
         "task_id": "corebench/capsule-7038571__question_<fullsha>"}``

    (Task-ID shape shown schematically: ``__question_<fullsha>``; the
    earlier ``__hard__q0`` form here was a stale illustrative example,
    not a real row.)

    Produces ``{native_capsule_id: {"capsule_id": ..., "results": [ {full_task_id
    -> value, ...}, ... ]}}`` — the SAME record shape the legacy list loader emits,
    keyed by native capsule id, with each question keyed by its FULL task_id
    (which is exactly what the submission carries, so ``_find_answer_for_key``
    matches it via the ``task_id`` alias). One ``results`` entry is emitted
    per JSONL row (not merged): repeated rows sharing one task_id pool
    through the existing per-question logic instead of last-ID-wins
    overwriting earlier references. Unique task_ids behave exactly as
    before; no scoring method changes.
    """
    per_capsule: dict[str, dict] = {}
    try:
        with jsonl_path.open() as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                task_id = obj.get("task_id")
                if not isinstance(task_id, str):
                    continue
                meta = obj.get("meta")
                meta = meta if isinstance(meta, dict) else {}
                cid = meta.get("capsule_id") or _native_from_task_id(task_id)
                if not cid:
                    continue
                ans = obj.get("answer")
                value = ans.get("value") if isinstance(ans, dict) else ans
                rec = per_capsule.setdefault(
                    cid, {"capsule_id": cid, "results": []})
                # One entry per row (lossless): repeated rows sharing one
                # task_id pool downstream instead of overwriting each other.
                rec["results"].append({task_id: value})
    except OSError:
        return {}
    return per_capsule


def _load_cohort_a_oracle(oracle_dir: Path) -> dict[str, dict]:
    """Map capsule_id -> oracle record, modern (JSONL) or legacy (list).

    Modern scitex-dataset ships the oracle as
    ``.scitex/dataset/ai-for-science/corebench/eval/answers.jsonl`` (one
    JSON object per line). This is preferred when found: ``oracle_dir`` may
    be that ``answers.jsonl`` file directly, or a directory containing it
    (either at the top level or under an ``eval/`` subdir). If no JSONL
    oracle is found we fall back to the legacy list-of-capsules JSON below.

    Legacy resolution (unchanged) tries a deliberately broad set of
    filename + dir-slug variants so a fresh install / CI runner doesn't
    need the symlink dance the paper-scitex-clew operator hit on
    2026-06-08. Tried filenames:

    - ``core_train.json`` / ``core_test.json`` (canonical CORE-Bench
      decrypted layout, also under a ``dataset/`` subdir)
    - ``questions_01.json`` / ``questions_02.json`` (the
      ``$HOME/.scitex/oracles/corebench/`` shipped layout — same JSON
      shape, just renamed)
    - ``questions_train.json`` / ``questions_test.json`` (an
      intermediate naming we've seen in transit)

    Tried dir locations relative to ``oracle_dir``:
    - ``oracle_dir/`` itself
    - ``oracle_dir/dataset/`` (CORE-Bench's own layout)
    - sibling ``corebench/`` directory if ``oracle_dir`` is something
      like ``$SCITEX_ORACLES_ROOT/cohort_a_corebench/`` and the actual
      data ships under ``$SCITEX_ORACLES_ROOT/corebench/``
    """
    # Modern scitex-dataset JSONL oracle takes precedence when present.
    if oracle_dir.is_file() and oracle_dir.suffix == ".jsonl":
        jsonl_candidates = [oracle_dir]
    else:
        jsonl_candidates = [
            oracle_dir / "answers.jsonl",
            oracle_dir / "eval" / "answers.jsonl",
        ]
    for jc in jsonl_candidates:
        if jc.is_file():
            recs = _load_cohort_a_oracle_jsonl(jc)
            if recs:
                return recs

    out: dict[str, dict] = {}
    bases: list[Path] = [oracle_dir, oracle_dir / "dataset"]
    # Sibling-fallback: cohort_a_corebench → corebench (and similar).
    sibling = oracle_dir.parent / "corebench"
    if sibling != oracle_dir and sibling.is_dir():
        bases.append(sibling)
        bases.append(sibling / "dataset")
    filenames = [
        "core_train.json", "core_test.json",
        "questions_01.json", "questions_02.json",
        "questions_train.json", "questions_test.json",
    ]
    seen_paths: set[Path] = set()
    for base in bases:
        for fn in filenames:
            p = base / fn
            if p in seen_paths or not p.is_file():
                continue
            seen_paths.add(p)
            try:
                with p.open() as f:
                    blob = json.load(f)
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(blob, list):
                continue
            for cap in blob:
                cid = cap.get("capsule_id")
                if cid and cid not in out:
                    out[cid] = cap
    return out


def score_cohort_a(
    capsule_id: str,
    claims_blob: Any,
    oracle: dict[str, dict],
) -> CapsuleResult:
    cap = CapsuleResult(capsule_id=capsule_id, status=CAPSULE_PARTIAL)
    record = oracle.get(capsule_id)
    if record is None:
        cap.status = CAPSULE_NO_ORACLE
        cap.note = f"capsule_id {capsule_id!r} not in cohort-A oracle (train+test)"
        return cap

    claims = _extract_claims_list(claims_blob)
    gt_results = record.get("results") or []
    if not gt_results:
        cap.status = CAPSULE_NO_ORACLE
        cap.note = "oracle record has empty results list"
        return cap

    # Collect per-question across the (typically 3) reproduced runs.
    per_question_values: dict[str, list[Any]] = {}
    for r in gt_results:
        if not isinstance(r, dict):
            continue
        for k, v in r.items():
            per_question_values.setdefault(k, []).append(v)

    for question, values in per_question_values.items():
        agent_ans, match_note = _find_answer_for_key(claims, question)
        # Calibrated-abstention dispatch (precedes the MALFORMED path
        # so an honest ``answer: null + reason: "agent abstained: ..."``
        # registers as INCONCLUSIVE / STATUS_PENDING rather than as a
        # missing answer). See module docstring + Step 3a/3b in
        # CLEW_EVAL_ADAPTER.md.
        claim_obj = _find_claim_for_key(claims, question)
        if _is_agent_abstention(claim_obj):
            cap.add(QResult(question=question, status=STATUS_PENDING,
                            expected=values[0],
                            got=claim_obj.get("answer") if claim_obj else None,
                            note=f"agent abstained: "
                                 f"{(claim_obj.get('reason') or '').strip()}"))
            continue
        if agent_ans is None:
            cap.add(QResult(question=question, status=STATUS_MALFORMED,
                            expected=values[0], got=None,
                            note=match_note or "agent did not answer"))
            continue

        sample = values[0]
        # Type dispatch mirroring CORE-Bench evaluations.py (numeric vs string vs list).
        if isinstance(sample, list):
            ok = _score_a_list(sample, agent_ans)
            cap.add(QResult(question=question,
                            status=STATUS_PASS if ok else STATUS_FAIL,
                            expected=sample, got=agent_ans,
                            note="list-set-equality"))
        elif isinstance(sample, (int, float)) and not isinstance(sample, bool):
            ag_f = _to_float(agent_ans)
            num_vals = [_to_float(v) for v in values if _to_float(v) is not None]
            if ag_f is None or not num_vals:
                cap.add(QResult(question=question, status=STATUS_MALFORMED,
                                expected=sample, got=agent_ans,
                                note="non-numeric agent answer or empty oracle"))
            else:
                ok, why = _score_a_numeric(num_vals, ag_f)
                cap.add(QResult(question=question,
                                status=STATUS_PASS if ok else STATUS_FAIL,
                                expected=sample, got=agent_ans, note=why))
        elif isinstance(sample, str):
            ok = _score_a_string(sample, agent_ans)
            cap.add(QResult(question=question,
                            status=STATUS_PASS if ok else STATUS_FAIL,
                            expected=sample, got=agent_ans,
                            note="case-insensitive-equality"))
        else:
            cap.add(QResult(question=question, status=STATUS_MALFORMED,
                            expected=sample, got=agent_ans,
                            note=f"unsupported oracle value type {type(sample).__name__}"))

    cap.finalize()
    return cap
