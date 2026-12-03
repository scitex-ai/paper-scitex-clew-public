"""Cohort C (BioMysteryBench preview) scoring.

All 5 preview problems use ``answer_rubric`` (free-text grading
criterion) → currently PENDING. The follow-up LLM-scorer PR will
backfill these records in-place; the per-question record below
carries everything the scorer needs (question, rubric, agent_ans).
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from _claims import _extract_claims_list, _find_answer_for_key
from _constants import (
    STATUS_PENDING,
    STATUS_MALFORMED,
    CAPSULE_NO_ORACLE,
    CAPSULE_PARTIAL,
)
from _results import CapsuleResult, QResult


def _load_cohort_c_oracle(oracle_dir: Path) -> list[dict]:
    p = oracle_dir / "problems.csv"
    if not p.is_file():
        return []
    with p.open(newline="") as f:
        return list(csv.DictReader(f))


def _cohort_c_ordinal_map(repo_root: Path, oracle_rows: list[dict]) -> dict[str, dict]:
    """Map 'problem-NN' (1-indexed) to the upstream oracle row.

    The masked questions.jsonl preserves upstream order, so the same
    N-th row is the truth for problem-NN.
    """
    out: dict[str, dict] = {}
    for i, row in enumerate(oracle_rows, start=1):
        ordinal = f"problem-{i:02d}"
        out[ordinal] = row
        # Also key by upstream `id` so callers that hand us the upstream
        # id directly still resolve correctly.
        uid = row.get("id")
        if uid:
            out.setdefault(uid, row)
    return out


def score_cohort_c(
    capsule_id: str,
    claims_blob: Any,
    oracle_by_id: dict[str, dict],
) -> CapsuleResult:
    cap = CapsuleResult(capsule_id=capsule_id, status=CAPSULE_PARTIAL)
    record = oracle_by_id.get(capsule_id)
    if record is None:
        cap.status = CAPSULE_NO_ORACLE
        cap.note = f"no cohort-C oracle row for {capsule_id!r}"
        return cap

    claims = _extract_claims_list(claims_blob)
    question = record.get("question", "")
    rubric = record.get("answer_rubric", "")
    agent_ans, _ = _find_answer_for_key(
        claims, capsule_id, key_aliases=("id", "question_id", "key")
    )
    if agent_ans is None:
        agent_ans, _ = _find_answer_for_key(claims, question)

    # FOLLOW-UP PR (LLM-scorer) hook: cohort-C rubric scoring requires
    # an LLM to interpret `answer_rubric` against `agent_ans`. The
    # follow-up scorer should produce STATUS_PASS / STATUS_FAIL with a
    # short rationale; the PENDING record below carries everything it
    # needs (question, rubric, agent_ans).
    if agent_ans is None:
        cap.add(QResult(question=record.get("id", capsule_id),
                        status=STATUS_MALFORMED,
                        expected=rubric, got=None,
                        note="agent did not produce a comparable answer"))
    else:
        cap.add(QResult(question=record.get("id", capsule_id),
                        status=STATUS_PENDING,
                        expected=rubric, got=agent_ans,
                        note="rubric-scoring pending LLM-scorer follow-up PR"))
    cap.finalize()
    return cap
