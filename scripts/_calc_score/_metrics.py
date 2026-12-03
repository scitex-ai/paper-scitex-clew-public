"""3-way scoring breakdown + precision / recall / F1.

The plain ``correct / total`` accuracy in the original scorer treats an
ABSTENTION (the agent did not answer the question — either the whole
``claims.json`` is missing for the capsule, or the claim object for the
question id is missing, or the ``answer`` field is null / empty /
whitespace) the same as a WRONG answer. That penalises agents that
abstain when they have no evidence (like SciTeX) and rewards agents
that hallucinate a plausible-looking string (which the verifier may
accept by chance).

This module provides:

- :data:`OUTCOME_CORRECT`, :data:`OUTCOME_WRONG`, :data:`OUTCOME_ABSTAIN`
  string constants (used in per-question dicts).
- :func:`classify_outcome` — given the per-question dict shape that the
  cohort scorers already emit, return one of the three outcomes.
- :func:`compute_3way` — aggregate a list of per-question dicts into the
  3-way headline (``n_correct`` / ``n_wrong`` / ``n_abstain`` / totals +
  precision / recall / F1).
- :func:`render_metrics_table` — pretty-print the per-arm 3-way table
  for the operator console.

Per-question dicts can come from any of the three cohort scorers; the
classifier honours both the cohort-B shape (``passed`` bool + ``got``)
and the cohort-A/C shape (``status`` in {PASS, FAIL, PENDING,
MALFORMED}). Cohort-C PENDING is mapped to ABSTAIN per operator
directive (the LLM-verifier has not decided yet — it's neither right
nor wrong).
"""

from __future__ import annotations

from typing import Iterable, Any


OUTCOME_CORRECT = "correct"
OUTCOME_WRONG = "wrong"
OUTCOME_ABSTAIN = "abstain"


def _is_blank_answer(value: Any) -> bool:
    """True if ``value`` represents 'no answer at all'.

    None, missing, or a whitespace-only string all count as abstain.
    Non-string, non-None values (numbers, lists, dicts, bools) count as
    a real answer — the agent committed to a value.
    """
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    return False


def classify_outcome(per_q: dict) -> str:
    """Classify a single per-question dict into correct/wrong/abstain.

    Accepted shapes (both already emitted by the cohort scorers):

    Cohort A / C shape::

        {"status": "PASS"|"FAIL"|"PENDING"|"MALFORMED", "got": ..., ...}

    Cohort B shape (no ``status`` field)::

        {"passed": bool, "got": ..., ...}

    Semantics
    ---------
    - ``status == "PASS"``                              -> ``correct``
    - ``status == "FAIL"``                              -> ``wrong``
    - ``status == "PENDING"``                           -> ``abstain``
        Cohort-C rubric rows the LLM-verifier hasn't decided yet.
    - ``status == "MALFORMED"``                         -> ``abstain``
        Agent didn't produce a comparable answer.
    - No ``status`` field (cohort B):
        - ``passed == True``                            -> ``correct``
        - blank ``got`` (None / "" / whitespace)        -> ``abstain``
        - non-blank ``got`` but ``passed == False``     -> ``wrong``
    """
    if not isinstance(per_q, dict):
        return OUTCOME_ABSTAIN

    status = per_q.get("status")
    if isinstance(status, str):
        s = status.upper()
        if s == "PASS":
            return OUTCOME_CORRECT
        if s == "FAIL":
            # FAIL means the verifier compared an answer and rejected it.
            # That's a fabrication / wrong answer, unless the agent did
            # not actually commit (blank `got`) in which case we treat
            # the verifier-FAIL as an abstain too.
            if _is_blank_answer(per_q.get("got")):
                return OUTCOME_ABSTAIN
            return OUTCOME_WRONG
        if s in ("PENDING", "MALFORMED"):
            return OUTCOME_ABSTAIN
        return OUTCOME_ABSTAIN

    # Cohort B shape: no `status`, just `passed` + `got`.
    if per_q.get("passed"):
        return OUTCOME_CORRECT
    if _is_blank_answer(per_q.get("got")):
        return OUTCOME_ABSTAIN
    return OUTCOME_WRONG


def compute_3way(per_q_results: Iterable[dict]) -> dict:
    """Aggregate per-question dicts into the headline metric block.

    Returns
    -------
    dict
        ``{"n_total", "n_correct", "n_wrong", "n_abstain",
        "precision", "recall", "f1"}`` where ``precision`` is
        ``correct / (correct + wrong)`` (i.e. precision *of the answers
        the agent committed to*), ``recall`` is ``correct / total``,
        and ``f1`` is the harmonic mean. Precision is ``None`` when the
        agent answered nothing (denominator zero); recall is ``0.0``
        when ``n_total == 0``; F1 is ``None`` when either component is
        ``None`` or both are ``0``.
    """
    n_total = n_correct = n_wrong = n_abstain = 0
    for pq in per_q_results:
        n_total += 1
        outcome = classify_outcome(pq)
        if outcome == OUTCOME_CORRECT:
            n_correct += 1
        elif outcome == OUTCOME_WRONG:
            n_wrong += 1
        else:
            n_abstain += 1

    answered = n_correct + n_wrong
    precision: float | None = (n_correct / answered) if answered else None
    recall: float = (n_correct / n_total) if n_total else 0.0
    if precision is None or (precision == 0.0 and recall == 0.0):
        f1: float | None = None
    elif (precision + recall) == 0:
        f1 = None
    else:
        f1 = 2 * precision * recall / (precision + recall)

    return {
        "n_total": n_total,
        "n_correct": n_correct,
        "n_wrong": n_wrong,
        "n_abstain": n_abstain,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def _fmt_pct(x: float | None) -> str:
    """Render a 0-1 ratio as a right-aligned NN.N% (or '   n/a' for None)."""
    if x is None:
        return "  n/a "
    return f"{x * 100:5.1f}%"


def render_metrics_table(per_arm: dict[str, dict]) -> str:
    """Render the HEADLINE METRICS table (3-way + P/R/F1) for the console.

    Parameters
    ----------
    per_arm
        Map ``arm -> per-arm dict``. Each per-arm dict must carry a
        ``metrics`` block in the shape that :func:`compute_3way`
        returns. Arms missing a metrics block are skipped silently
        (defensive — the caller should always provide one).
    """
    lines: list[str] = []
    lines.append("HEADLINE METRICS (3-way breakdown + P/R/F1)")

    arm_w = max([len("ARM")] + [len(a) for a in per_arm])
    header = (f"{'ARM':<{arm_w}} | {'CORRECT':>7} | {'WRONG':>5} | "
              f"{'ABSTAIN':>7} | {'TOTAL':>5} | "
              f"{'PREC':>6} | {'RECALL':>6} | {'F1':>6}")
    lines.append(header)
    lines.append("-" * len(header))

    for arm, info in per_arm.items():
        m = info.get("metrics")
        if not isinstance(m, dict):
            continue
        lines.append(
            f"{arm:<{arm_w}} | "
            f"{m['n_correct']:>7} | {m['n_wrong']:>5} | "
            f"{m['n_abstain']:>7} | {m['n_total']:>5} | "
            f"{_fmt_pct(m.get('precision')):>6} | "
            f"{_fmt_pct(m.get('recall')):>6} | "
            f"{_fmt_pct(m.get('f1')):>6}"
        )

    lines.append("")
    lines.append(
        "Note: ABSTAIN includes claims.json missing for capsule "
        "(e.g. timeout / no-claims), missing claim object for question_id, "
        "and empty/whitespace answer field. Cohort-C rubric rows pending "
        "the LLM-verifier are counted as ABSTAIN."
    )
    return "\n".join(lines)


def collect_per_question_for_metrics(per_arm_dict: dict) -> list[dict]:
    """Flatten a per-arm dict's ``per_capsule[*].per_question`` lists.

    The cohort scorers each store per-question dicts under ``per_arm[arm]
    ["per_capsule"][i]["per_question"]``; this helper collects them into
    one flat list that :func:`compute_3way` can consume.
    """
    out: list[dict] = []
    for cap in per_arm_dict.get("per_capsule") or []:
        for pq in cap.get("per_question") or []:
            out.append(pq)
    return out


__all__ = [
    "OUTCOME_CORRECT",
    "OUTCOME_WRONG",
    "OUTCOME_ABSTAIN",
    "classify_outcome",
    "compute_3way",
    "render_metrics_table",
    "collect_per_question_for_metrics",
]
