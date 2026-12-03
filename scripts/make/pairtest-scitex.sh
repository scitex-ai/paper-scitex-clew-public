#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# File: scripts/make/pairtest-scitex.sh
#
# Cohort-A experiment runbook, step 2 — SMOKE-TEST one scitex capsule.
#
# Thin wrapper for `make pairtest-scitex`. Submits a SINGLE cohort-A
# capsule (array index 1) on the SciTeX arm, so you can confirm the
# spec emitter + launcher path is green before firing the full 90x2
# wave. Uses the SLURM-array submitter (which resolves the per-cohort
# stdio dir and per-arm job name from config/SPARTAN.yaml).
#
# COHORT_ARM=scitex is set BOTH as a shell env var (so the submitter's
# per-arm JOB_NAME picks it up and `--export=ALL` propagates it into
# the job) AND on the sbatch `--export` line.
#
# Run from a Spartan login/reservation shell after:
#     source scripts/cohorts/_shared/launcher/spartan_preamble.sh
#
# Usage:
#   bash scripts/make/pairtest-scitex.sh [<extra sbatch args>...]

set -euo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${PAPER_SCITEX_CLEW_ROOT:-$(cd "${SELF_DIR}/../.." && pwd)}"
SUBMIT="${ROOT}/scripts/cohorts/_shared/launcher/spartan_submit_array.sh"

exec env COHORT_ARM=scitex bash "${SUBMIT}" \
    --cohort A \
    --export=ALL,COHORT_ARM=scitex \
    --array=1-1 \
    "$@"

# EOF
