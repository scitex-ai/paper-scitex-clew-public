#!/usr/bin/env python3
"""Helper: run a bixNN_run.py script 3 times (run, run, tamper) and build
the per-capsule summary.json with reproducibility + tamper test results."""

from __future__ import annotations
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time

# Repo-root anchor SSoT ($PAPER_SCITEX_CLEW_ROOT still overrides, inside the
# helper). NEVER count parent directories here: this used to be `parents[3]`
# while the sibling _finalize_batch2.py counted one FEWER for the same
# directory and silently wrote to <repo>/scripts/data/.
# See scripts/_shared/_paths.py.
_SCRIPTS_DIR = next(
    (
        p
        for p in pathlib.Path(__file__).resolve().parents
        if (p / "_shared/_paths.py").is_file()
    ),
    None,
)
if _SCRIPTS_DIR is None:
    raise RuntimeError(f"scripts/_shared/_paths.py not found above {__file__}")
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from _shared._paths import project_root  # noqa: E402

ROOT = project_root(__file__)

# Use the active interpreter unless $PAPER_SCITEX_CLEW_PYTHON overrides; this
# avoids the previous hardcoded /home/ywatanabe/.venv/bin/python.
PYTHON = os.environ.get("PAPER_SCITEX_CLEW_PYTHON", sys.executable)


def run(script: str, args):
    t0 = time.time()
    r = subprocess.run(
        [PYTHON, f"scripts/cohorts/{script}"] + list(args),
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    rt = time.time() - t0
    if r.returncode != 0:
        raise SystemExit(
            f"FAIL {script} {args}: rc={r.returncode}\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
        )
    out = ROOT / f"scripts/cohorts/{script.replace('.py', '')}_out" / "summary.json"
    s = json.loads(out.read_text())
    sid = None
    for line in r.stdout.splitlines():
        if "SciTeX" in line and "PID" in line:
            sid = line.split("|")[1].split("(")[0].strip()
            break
    return s, sid, rt


def hashes(s):
    return {q: hashlib.sha256(v.encode()).hexdigest() for q, v in s["answers"].items()}


def build(
    short_id,
    capsule_uuid,
    n_cells,
    n_code,
    q_meta,
    mutation_desc,
    compile_notes,
    dependencies_added=None,
    tamper_args=("--tamper",),
):
    script = short_id.replace("-", "") + "_run.py"
    print(f"=== {short_id}: run 1 ===")
    s1, sid1, rt1 = run(script, [])
    print(f"=== {short_id}: run 2 ===")
    s2, sid2, rt2 = run(script, [])
    print(f"=== {short_id}: tamper ===")
    st, sidt, rtt = run(script, list(tamper_args))

    h1, h2, ht = hashes(s1), hashes(s2), hashes(st)
    qs = list(s1["answers"].keys())
    flipped = {q: h1[q] != ht[q] for q in qs}

    questions = {}
    for q, meta in q_meta.items():
        questions[q] = {
            "eval_mode": meta["eval_mode"],
            "ideal": meta["ideal"],
            "our_answer": s1["answers"][q],
            "match": s1["match_vs_reference"][q] == "MATCH",
            "claim_id": f"{short_id.replace('-', '')}_{q.split('-')[-1]}_answer",
        }

    summary = {
        "capsule_id": short_id,
        "capsule_uuid": capsule_uuid,
        "kernel": "python3 (ipykernel)",
        "n_cells": n_cells,
        "n_code": n_code,
        "n_questions_total": len(q_meta),
        "n_questions_evaluated": len(q_meta),
        "questions": questions,
        "claim_hashes": {
            f"{short_id.replace('-', '')}_{q.split('-')[-1]}_answer_sha256": h1[q]
            for q in qs
        },
        "reproducibility_test": {
            "n_runs": 2,
            "session_ids": [sid1, sid2],
            "all_hashes_match": h1 == h2,
            "per_question_hash_match": {q: h1[q] == h2[q] for q in qs},
            "runtime_run1_s": round(rt1, 2),
            "runtime_run2_s": round(rt2, 2),
        },
        "tamper_test": {
            "session_id": sidt,
            "mutation": mutation_desc,
            "hashes_before": h1,
            "hashes_after": ht,
            "per_question_flipped": flipped,
            "tamper_detected": any(flipped.values()),
            "tamper_localized": [q for q, f in flipped.items() if f],
            "tamper_insulated": [q for q, f in flipped.items() if not f],
        },
        "match_vs_reference": s1["match_vs_reference"],
        "all_session_ids": [sid1, sid2, sidt],
        "dependencies_added": dependencies_added or [],
        "compile_notes": compile_notes,
    }
    out = ROOT / f"data/cohort_b_bixbench/capsules/{short_id}/summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"wrote {out}")
    print(
        "match:",
        s1["match_vs_reference"],
        "repro:",
        h1 == h2,
        "tamper:",
        any(flipped.values()),
    )
    return summary


if __name__ == "__main__":
    raise SystemExit("import-only; call build(...)")
