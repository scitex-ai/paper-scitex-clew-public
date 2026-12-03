"""Cohort B (BixBench) scoring.

Dispatches per-question on the ``eval_mode`` field:

- ``str_verifier``  : case-insensitive equality after ``strip()``, with
  a numeric-string fallback (e.g. ``"19,159"`` vs ``"19159"``,
  ``"0.05"`` vs ``"0.0500"``).
- ``range_verifier``: parses ``(lo, hi)`` / ``[lo, hi]`` from ``ideal``,
  checks ``lo <= agent_answer <= hi``.
- ``llm_verifier``  : marked PENDING — see the FOLLOW-UP PR hook below.
"""

from __future__ import annotations

import json
import math
import re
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
from _numeric import _normalize_numeric_string, _to_float
from _results import CapsuleResult, QResult


_RANGE_RE = re.compile(r"^\s*[\(\[]\s*(?P<lo>[-+0-9.eE]+)\s*,\s*(?P<hi>[-+0-9.eE]+)\s*[\)\]]\s*$")


def _score_b_str(expected: Any, reported: Any) -> bool:
    if expected is None:
        return False
    ex_norm = str(expected).strip().lower()
    rep_norm = str(reported).strip().lower()
    if ex_norm == rep_norm:
        return True
    # Also try treating both as numeric strings (handles "19,159" vs "19159"
    # and "0.05" vs "0.0500" by float-comparison fallback).
    ex_num = _to_float(_normalize_numeric_string(str(expected)))
    rep_num = _to_float(_normalize_numeric_string(str(reported)))
    if ex_num is not None and rep_num is not None:
        return math.isclose(ex_num, rep_num, rel_tol=1e-9, abs_tol=1e-9)
    return False


def _score_b_range(ideal: str, reported: Any) -> tuple[bool, str]:
    m = _RANGE_RE.match(str(ideal))
    if not m:
        return False, f"unparseable-range-ideal:{ideal!r}"
    lo, hi = float(m.group("lo")), float(m.group("hi"))
    if lo > hi:
        lo, hi = hi, lo
    rep = _to_float(reported)
    if rep is None:
        return False, f"non-numeric-agent-answer:{reported!r}"
    return lo <= rep <= hi, f"range=[{lo},{hi}]"


def _natural_sort_key(s: str) -> list:
    """Split into (str, int) chunks for human-friendly ordering of bix-10-q2 etc."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def _load_cohort_b_oracle(oracle_dir: Path) -> dict[str, dict]:
    """Map question_id (e.g. 'bix-10-q1') -> record."""
    p = oracle_dir / "BixBench.jsonl"
    out: dict[str, dict] = {}
    if not p.is_file():
        return out
    with p.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            qid = rec.get("question_id")
            if qid:
                out[qid] = rec
    return out


def score_cohort_b(
    capsule_id: str,
    claims_blob: Any,
    oracle_by_qid: dict[str, dict],
) -> CapsuleResult:
    cap = CapsuleResult(capsule_id=capsule_id, status=CAPSULE_PARTIAL)
    claims = _extract_claims_list(claims_blob)

    # All BixBench question_ids that belong to this capsule.
    relevant_qids = [
        qid for qid, rec in oracle_by_qid.items()
        if rec.get("short_id") == capsule_id
    ]
    if not relevant_qids:
        cap.status = CAPSULE_NO_ORACLE
        cap.note = f"no BixBench questions found with short_id={capsule_id!r}"
        return cap

    for qid in sorted(relevant_qids, key=_natural_sort_key):
        rec = oracle_by_qid[qid]
        eval_mode = rec.get("eval_mode")
        ideal = rec.get("ideal")
        # Agent claim lookup: prefer question_id, fall back to question text.
        agent_ans, match_note = _find_answer_for_key(
            claims, qid, key_aliases=("question_id", "id", "key")
        )
        if agent_ans is None:
            agent_ans, match_note = _find_answer_for_key(
                claims, rec.get("question") or qid
            )

        if eval_mode == "str_verifier":
            if agent_ans is None:
                cap.add(QResult(question=qid, status=STATUS_MALFORMED,
                                expected=ideal, got=None,
                                note=match_note or "agent did not answer"))
            else:
                ok = _score_b_str(ideal, agent_ans)
                cap.add(QResult(question=qid,
                                status=STATUS_PASS if ok else STATUS_FAIL,
                                expected=ideal, got=agent_ans,
                                note="str_verifier"))
        elif eval_mode == "range_verifier":
            if agent_ans is None:
                cap.add(QResult(question=qid, status=STATUS_MALFORMED,
                                expected=ideal, got=None,
                                note=match_note or "agent did not answer"))
            else:
                ok, why = _score_b_range(ideal, agent_ans)
                cap.add(QResult(question=qid,
                                status=STATUS_PASS if ok else STATUS_FAIL,
                                expected=ideal, got=agent_ans,
                                note=f"range_verifier;{why}"))
        elif eval_mode == "llm_verifier":
            # FOLLOW-UP PR (LLM-scorer) hook: this branch is where the
            # cohort-B LLM verifier will plug in. The follow-up should:
            #   1. read rec['question'] + rec['ideal'] + agent_ans,
            #   2. ask an LLM to judge correctness with a small rubric,
            #   3. emit STATUS_PASS / STATUS_FAIL with a short rationale
            #      in `note`. For now we mark PENDING so the per-question
            #      record is unambiguous and backfillable.
            cap.add(QResult(question=qid, status=STATUS_PENDING,
                            expected=ideal, got=agent_ans,
                            note="llm_verifier (pending LLM-scorer follow-up PR)"))
        else:
            cap.add(QResult(question=qid, status=STATUS_MALFORMED,
                            expected=ideal, got=agent_ans,
                            note=f"unknown eval_mode {eval_mode!r}"))

    cap.finalize()
    return cap
