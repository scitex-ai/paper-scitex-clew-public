#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# File: scripts/make/run-cohort-a.sh
#
# Cohort-A experiment runbook, step 3 — RUN the full 90x2 paired wave.
#
# Thin wrapper for `make run-cohort-a`. Submits BOTH arms of the full
# cohort-A array (90 capsules each) as two independent SLURM array
# jobs, capped at 6 concurrent tasks per arm (`--array=1-90%6`, per the
# 2026-07-03 walltime/concurrency tuning):
#
#   - scitex arm : prompt.tmpl        (SciTeX/Clew playbook)
#   - plain  arm : prompt_plain.tmpl  (no-skill baseline)
#
# Each arm's runs land under a per-arm dir (cohort_a_scitex/ vs
# cohort_a_plain/) so the two waves never clobber each other. COHORT_ARM
# is set as a shell env var (so the submitter's per-arm JOB_NAME picks
# it up and `--export=ALL` propagates it into the job) AND on the sbatch
# `--export` line.
#
# Run from a Spartan login/reservation shell after:
#     source scripts/cohorts/_shared/launcher/spartan_preamble.sh
#
# Usage:
#   bash scripts/make/run-cohort-a.sh [<extra sbatch args>...]

set -euo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${PAPER_SCITEX_CLEW_ROOT:-$(cd "${SELF_DIR}/../.." && pwd)}"
SUBMIT="${ROOT}/scripts/cohorts/_shared/launcher/spartan_submit_array.sh"

# ----------------------------------------------------------------------
# Submission-gate pre-run verify (submission-gate PR, 2026-07-04).
#
# Both arms submit through the pre-submission gate (clew_submit.py ->
# `scitex-dev gate`; scitex enforces clew + dataset, plain enforces dataset
# only). Guard against a silently HALF-ENFORCED gate before
# spending compute. AUTHORITATIVE check runs in the SOLVER SIF's env, e.g.:
#     apptainer exec <sac-scitex.sif> \
#         bash scripts/cohorts/_shared/launcher/verify_gate_available.sh
# Here on the submitting shell we run it BEST-EFFORT: if scitex-dev is on
# PATH we hard-abort on a missing check; if it's absent (expected — the gate
# lives in the SIF) we only warn. Per-capsule, clew_submit.py fails CLOSED
# if the gate is missing/half-enforced, so an ungated submission never
# greens a run regardless. Skip entirely with CLEW_SUBMIT_GATE=0 (baseline).
# ----------------------------------------------------------------------
VERIFY_GATE="${ROOT}/scripts/cohorts/_shared/launcher/verify_gate_available.sh"
if [ "${CLEW_SUBMIT_GATE:-1}" != "0" ]; then
    if command -v scitex-dev >/dev/null 2>&1; then
        echo "[run-cohort-a] pre-run gate verify (submitting shell)"
        bash "${VERIFY_GATE}" || {
            echo "[run-cohort-a] FATAL: submission gate is not fully registered — aborting launch." >&2
            echo "[run-cohort-a]   (set CLEW_SUBMIT_GATE=0 to run the baseline without the gate.)" >&2
            exit 1
        }
    else
        echo "[run-cohort-a] NOTE: scitex-dev not on the submitting shell PATH — skipping the" >&2
        echo "[run-cohort-a]   best-effort verify here. Run it inside the SOLVER SIF to confirm:" >&2
        echo "[run-cohort-a]     apptainer exec <sif> bash ${VERIFY_GATE}" >&2
        echo "[run-cohort-a]   clew_submit.py still fails CLOSED per-capsule if the gate is absent." >&2
    fi
fi

echo "[run-cohort-a] submitting SciTeX arm (90 capsules, %6 concurrent)"
env COHORT_ARM=scitex bash "${SUBMIT}" \
    --cohort A \
    --export=ALL,COHORT_ARM=scitex \
    --array=1-90%6 \
    "$@"

echo "[run-cohort-a] submitting plain arm (90 capsules, %6 concurrent)"
env COHORT_ARM=plain bash "${SUBMIT}" \
    --cohort A \
    --export=ALL,COHORT_ARM=plain \
    --array=1-90%6 \
    "$@"

echo "[run-cohort-a] both arms submitted. Score with: make score-cohort-a"

# EOF
