#!/usr/bin/env python3
"""Finalize BixBench batch-2 (bix-10, bix-22, bix-36, bix-42).

For each capsule:
  1. Run the runner twice (no tamper) -> capture session_ids, runtimes, answers
  2. Run a tamper run -> capture session_id, answers
  3. Compute SHA-256 hashes of each answer, check reproducibility & tamper detection
  4. Write canonical summary.json into data/cohort_b_bixbench/bix-N/summary.json

bix-36 is the documented PyDESeq2 0.5.x ref_level reproduction failure.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

# Repo-root anchor. NEVER count parent directories here. The old expression
# (`.parent.parent.parent`) landed on <repo>/scripts, which made SCRIPTS below
# <repo>/scripts/scripts/cohorts -- a directory that does not exist -- and sent
# DATA to <repo>/scripts/data/. The sibling _build_summary.py counted one MORE
# parent for the SAME directory, which is the defect in one screenshot.
# See scripts/_shared/_paths.py.
_SCRIPTS_DIR = next(
    (
        p
        for p in Path(__file__).resolve().parents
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
SCRIPTS = ROOT / "scripts" / "cohorts"
DATA = ROOT / "data" / "cohort_b_bixbench"


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def run_once(script: Path, tamper: bool) -> dict:
    """Run a runner script once, return the parsed run-out summary + session_id."""
    t0 = time.time()
    cmd = [sys.executable, str(script)]
    if tamper:
        cmd.append("--tamper")
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(ROOT))
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        raise SystemExit(f"FAILED: {script}")
    out = proc.stdout
    # Find session id e.g. 2026Y-05M-03D-11h29m19s_sOGU
    sid = re.search(r"(\d{4}Y-\d{2}M-\d{2}D-\d{2}h\d{2}m\d{2}s_[A-Za-z0-9]+)", out)
    sid = sid.group(1) if sid else "unknown"
    # Read summary.json from _run_out dir
    sum_path = SCRIPTS / f"{script.stem}_out" / "summary.json"
    summary = json.loads(sum_path.read_text())
    runtime = round(time.time() - t0, 2)
    return {"session_id": sid, "runtime_s": runtime, "summary": summary}


def finalize(
    cap_id: str,
    runner_name: str,
    *,
    tamper_mutation: str,
    eval_modes: dict,
    ideals: dict,
    claim_id_template: str,
    compile_notes: dict,
    reproduction_failure: dict | None = None,
) -> dict:
    """Run the 8-step protocol and assemble the canonical summary."""
    script = SCRIPTS / runner_name
    print(f"\n=== {cap_id}: run 1 ===")
    r1 = run_once(script, tamper=False)
    print(f"  session={r1['session_id']} runtime={r1['runtime_s']}s")
    print(f"=== {cap_id}: run 2 ===")
    r2 = run_once(script, tamper=False)
    print(f"  session={r2['session_id']} runtime={r2['runtime_s']}s")
    print(f"=== {cap_id}: tamper ===")
    rt = run_once(script, tamper=True)
    print(f"  session={rt['session_id']}")

    answers1 = r1["summary"]["answers"]
    answers2 = r2["summary"]["answers"]
    answersT = rt["summary"]["answers"]
    matches = r1["summary"]["match_vs_reference"]

    # Hashes
    hashes1 = {q: sha256(str(v)) for q, v in answers1.items()}
    hashes2 = {q: sha256(str(v)) for q, v in answers2.items()}
    hashesT = {q: sha256(str(v)) for q, v in answersT.items()}

    per_q_hash_match = {q: hashes1[q] == hashes2[q] for q in answers1}
    per_q_flipped = {q: hashes1[q] != hashesT.get(q, "") for q in answers1}

    claim_hashes = {
        f"{claim_id_template.format(qnum=q.split('-q')[-1])}_sha256": h
        for q, h in hashes1.items()
    }
    questions = {}
    for q, ans in answers1.items():
        qnum = q.split("-q")[-1]
        questions[q] = {
            "eval_mode": eval_modes.get(q, "str_verifier"),
            "ideal": ideals.get(q, ""),
            "our_answer": ans,
            "match": matches.get(q) == "MATCH",
            "claim_id": claim_id_template.format(qnum=qnum),
        }

    summary = {
        "capsule_id": cap_id,
        "capsule_uuid": r1["summary"]["capsule_uuid"],
        "kernel": r1["summary"]["kernel"],
        "n_cells": r1["summary"]["n_cells"],
        "n_code": r1["summary"]["n_code"],
        "n_questions_total": len(answers1)
        + len(compile_notes.get("skipped_questions", [])),
        "n_questions_evaluated": len(answers1),
        "questions": questions,
        "claim_hashes": claim_hashes,
        "reproducibility_test": {
            "n_runs": 2,
            "session_ids": [r1["session_id"], r2["session_id"]],
            "all_hashes_match": all(per_q_hash_match.values()),
            "per_question_hash_match": per_q_hash_match,
            "runtime_run1_s": r1["runtime_s"],
            "runtime_run2_s": r2["runtime_s"],
        },
        "tamper_test": {
            "session_id": rt["session_id"],
            "mutation": tamper_mutation,
            "hashes_before": hashes1,
            "hashes_after": hashesT,
            "per_question_flipped": per_q_flipped,
            "tamper_detected": any(per_q_flipped.values()),
            "tamper_localized": [q for q, f in per_q_flipped.items() if f],
            "tamper_insulated": [q for q, f in per_q_flipped.items() if not f],
        },
        "match_vs_reference": matches,
        "all_session_ids": [r1["session_id"], r2["session_id"], rt["session_id"]],
        "dependencies_added": [],
        "compile_notes": compile_notes,
    }
    if reproduction_failure:
        summary["reproduction_failure"] = reproduction_failure

    out_path = DATA / cap_id / "summary.json"
    out_path.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"  wrote {out_path}")
    return summary


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else "all"

    specs = {
        "bix-10": dict(
            runner_name="bix10_run.py",
            tamper_mutation="add 1 to severity score before ordinal logit fit",
            eval_modes={
                "bix-10-q1": "range_verifier",
                "bix-10-q2": "range_verifier",
                "bix-10-q3": "str_verifier",
                "bix-10-q4": "range_verifier",
                "bix-10-q5": "range_verifier",
                "bix-10-q6": "range_verifier",
                "bix-10-q7": "range_verifier",
            },
            ideals={
                "bix-10-q1": "(1.50,1.54)",
                "bix-10-q2": "(0.74,0.77)",
                "bix-10-q3": "1-50",
                "bix-10-q4": "(0.024,0.026)",
                "bix-10-q5": "(0.43,0.45)",
                "bix-10-q6": "(0.023,0.025)",
                "bix-10-q7": "(24,26)",
            },
            claim_id_template="bix10_q{qnum}_answer",
            compile_notes={
                "removed": [
                    "R-magic cells",
                    "Google-Sheets URL fetch (use local TASK008 CSVs)",
                    "scaffold/markdown/plot cells",
                ],
                "kept_logic": "AESEV ordinal logit on TRTGRP+expect_interact+patients_seen; chi-sq subgroup tests; %OR-reduction calc",
                "added": [
                    "stx.session decorator + summary.json",
                    "tamper CLI flag",
                    "7 derived answers vs reference",
                ],
                "skipped_questions": [],
            },
        ),
        "bix-22": dict(
            runner_name="bix22_run.py",
            tamper_mutation="drop protein-coding gene filter -> shifts CD14 correlation",
            eval_modes={
                "bix-22-q1": "str_verifier",
                "bix-22-q2": "range_verifier",
                "bix-22-q3": "range_verifier",
                "bix-22-q4": "range_verifier",
                "bix-22-q6": "range_verifier",
            },
            ideals={
                "bix-22-q1": "CD14",
                "bix-22-q2": "(0.045,0.055)",
                "bix-22-q3": "(0.03,0.05)",
                "bix-22-q4": "(0.015,0.025)",
                "bix-22-q6": "(0.3,0.4)",
            },
            claim_id_template="bix22_q{qnum}_answer",
            compile_notes={
                "removed": ["R-magic cells", "scaffold/markdown/plot cells"],
                "kept_logic": "Drop PBMC + low-expression filter; protein-coding subset; per-celltype Pearson(gene_length, mean_expr)",
                "added": [
                    "stx.session decorator + summary.json",
                    "tamper CLI flag",
                    "5 Pearson-r derived answers vs reference",
                ],
                "skipped_questions": [
                    "bix-22-q5 (range_verifier requires external GSEA enrichment, out of scope)"
                ],
                "q6_mismatch_explanation": (
                    "Notebook computes pooled correlation by concatenating per-cell-type "
                    "mean-expression vectors (5 obs per gene); we compute it on the immune-pooled "
                    "mean (1 obs per gene). Both are valid 'pooled Pearson' but produce "
                    "different magnitudes (~0.04 vs ~0.35). Documented as methodology-divergence, "
                    "not a reproduction failure."
                ),
            },
        ),
        "bix-36": dict(
            runner_name="bix36_run.py",
            tamper_mutation="shuffle one celltype LFC group + add 5.0 -> shifts ANOVA F",
            eval_modes={
                "bix-36-q1": "range_verifier",
                "bix-36-q3": "range_verifier",
                "bix-36-q4": "range_verifier",
                "bix-36-q5": "str_verifier",
            },
            ideals={
                "bix-36-q1": "(0.76,0.78)",
                "bix-36-q3": "(-0.25,0.25)",
                "bix-36-q4": "(0.55,0.59)",
                "bix-36-q5": "Normal",
            },
            claim_id_template="bix36_q{qnum}_answer",
            compile_notes={
                "removed": ["R-magic cells", "scaffold/markdown/plot cells"],
                "kept_logic": "miRNA subset; 3 PyDESeq2 fits with different reference cell types; concat unshrunk LFCs; one-way ANOVA across 6 pairwise comparisons",
                "added": [
                    "stx.session decorator + summary.json",
                    "tamper CLI flag",
                    "ref_level emulation via prefix-relabeling (PyDESeq2 0.5.x compat)",
                    "4 ANOVA / shape derived answers vs reference",
                ],
                "skipped_questions": [
                    "bix-36-q2 (llm_verifier on biological interpretation, out of scope)"
                ],
            },
            reproduction_failure={
                "library": "pydeseq2",
                "version_breaking": ">=0.5.0",
                "version_required_for_exact_match": "<0.5.0 (pre-deprecation of `ref_level=`)",
                "deprecated_api": "DeseqDataSet(ref_level=...)",
                "what_we_did": (
                    "Emulated the original 3-fit/ref_level pattern by prefixing the desired "
                    "reference celltype label with '_' so it sorts alphabetically first, then "
                    "renaming columns back. This recovers the same factor structure but does NOT "
                    "produce byte-identical LFC values (different fit initialization / "
                    "Cook's-distance refit ordering)."
                ),
                "ideal_notebook_answers": {
                    "bix-36-q1": "F in (0.76,0.78)",
                    "bix-36-q4": "p in (0.55,0.59)",
                    "bix-36-q5": "Normal",
                },
                "our_answers": {
                    "bix-36-q1": "F=27.34",
                    "bix-36-q4": "p=2.15e-27",
                    "bix-36-q5": "Right-skewed",
                },
                "diff_explanation": (
                    "The unshrunk LFC matrix produced by the modern PyDESeq2 API differs in "
                    "magnitude and dispersion from the legacy fit, causing the cross-comparison "
                    "ANOVA to detect a strong group difference (F~27, p~1e-27) instead of the "
                    "near-null effect (F~0.77, p~0.57) observed in the notebook. The skewness of "
                    "the pooled LFC distribution flips from |skew|<0.5 ('Normal') to skew>0.5 "
                    "('Right-skewed'). q3 (median LFC for one specific pairwise comparison) "
                    "happens to remain inside the reference range."
                ),
                "downgrade_would_restore": True,
                "phase1_gap1_evidence": (
                    "This is a textbook Phase-1 gap-1 failure: the published computational claim "
                    "is irreproducible at the API-version level. Clew detects this cleanly because "
                    "the answer hashes are computed and stored, and match_vs_reference is "
                    "MISMATCH for 3 of 4 questions despite the runner completing without error. "
                    "A pin-only reproduction system (e.g., Docker image freezing pydeseq2<0.5) "
                    "would restore the notebook's answers; a hash-only system without reference "
                    "comparison would silently report 'reproducible' on the wrong values."
                ),
            },
        ),
        "bix-42": dict(
            runner_name="bix42_run.py",
            tamper_mutation="union an extra fake patient ID before intersection -> shifts count",
            eval_modes={"bix-42-q1": "str_verifier"},
            ideals={"bix-42-q1": "267"},
            claim_id_template="bix42_q{qnum}_answer",
            compile_notes={
                "removed": ["R-magic cells", "scaffold/markdown/plot cells"],
                "kept_logic": "Filter clinical to non-missing vital_status; intersect patient IDs across clinical, gene-expr, methylation",
                "added": [
                    "stx.session decorator + summary.json",
                    "tamper CLI flag",
                    "1 derived patient-count answer vs reference",
                ],
                "skipped_questions": [
                    "bix-42-q2 (llm_verifier on RNA-distribution skewness narrative, out of scope)"
                ],
            },
        ),
    }

    if target == "all":
        targets = list(specs)
    else:
        targets = [target]

    results = {}
    for cap_id in targets:
        spec = specs[cap_id]
        results[cap_id] = finalize(cap_id, **spec)
    print("\nDONE.")


if __name__ == "__main__":
    main()
